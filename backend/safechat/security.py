import base64
import hashlib
import hmac
import io
import os
import re
import secrets
import struct
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from urllib.parse import quote

try:
    import segno
except ImportError:
    segno = None

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Request

EMAIL_PATTERN = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
STUDENT_ID_PATTERN = re.compile(r'^\d{7}$')
ENC_PREFIX = 'enc:v2:'


def validate_student_id(student_id: str, email: str | None = None) -> str:
    cleaned = student_id.strip()
    if not STUDENT_ID_PATTERN.match(cleaned):
        raise ValueError('Student ID must be a 7-digit university ID (e.g., 1089229).')
    if email and email.endswith('@students.adu.ac.ae'):
        local_part = email.split('@', 1)[0]
        if local_part != cleaned:
            raise ValueError('Student ID must match your university email ID.')
    return cleaned


def validate_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not EMAIL_PATTERN.match(cleaned):
        raise ValueError('Enter a valid email address.')
    allowed_raw = os.getenv('ALLOWED_EMAIL_DOMAINS', 'students.adu.ac.ae').strip()
    if allowed_raw and allowed_raw != '*':
        domains = [d.strip().lower() for d in allowed_raw.split(',') if d.strip()]
        domain = cleaned.rsplit('@', 1)[1]
        if domain not in domains:
            raise ValueError(f'Use your university email ({", ".join(domains)}).')
    return cleaned


def validate_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError('Password must be at least 12 characters long.')
    has_upper = any(ch.isupper() for ch in password)
    has_lower = any(ch.islower() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    has_symbol = any(not ch.isalnum() for ch in password)
    if not (has_upper and has_lower and has_digit and has_symbol):
        raise ValueError('Password must include uppercase, lowercase, a number, and a symbol.')
    return password


class DecryptionError(Exception):
    """The stored value is not ours, was changed, or belongs to another row."""


def parse_key(raw: str) -> bytes:
    """Decode a random 256-bit key written as base64."""
    try:
        key = base64.b64decode(raw, validate=True)
    except ValueError:
        key = b''
    if len(key) != 32:
        raise RuntimeError('The encryption key must be 32 random bytes in base64. See README.md.')
    return key


def _encryption_key() -> bytes:
    raw = os.getenv('MESSAGE_ENCRYPTION_KEY', '').strip()
    if not raw:
        raise RuntimeError('MESSAGE_ENCRYPTION_KEY is not set. The server cannot start without it.')
    return parse_key(raw)


def check_encryption_key():
    """Called once at startup so a missing or invalid key stops the server."""
    _encryption_key()


def encrypt_text(plaintext: str, context: str, key: bytes | None = None) -> str:
    """Encrypt text. The context names the row it belongs to and is checked on decryption."""
    if not plaintext:
        return ''
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key or _encryption_key()).encrypt(nonce, plaintext.encode('utf-8'), context.encode())
    return ENC_PREFIX + base64.b64encode(nonce + ciphertext).decode('ascii')


def decrypt_text(stored: str, context: str, key: bytes | None = None) -> str:
    if not stored:
        return ''
    if not stored.startswith(ENC_PREFIX):
        raise DecryptionError('Stored value is not in the enc:v2 format.')
    try:
        blob = base64.b64decode(stored[len(ENC_PREFIX):], validate=True)
        nonce, ciphertext = blob[:12], blob[12:]
        return AESGCM(key or _encryption_key()).decrypt(nonce, ciphertext, context.encode()).decode('utf-8')
    except (ValueError, InvalidTag):
        raise DecryptionError('Stored value failed the authentication check.') from None


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def totp_uri(secret: str, email: str, issuer: str = 'SafeChat AI') -> str:
    label = quote(f'{issuer}:{email}')
    return f'otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits=6&period=30'


def totp_qr_svg(uri: str) -> str | None:
    if segno is None:
        return None
    buf = io.BytesIO()
    segno.make(uri, error='m').save(buf, kind='svg', xmldecl=False, scale=4, border=2, dark='#111827', light='#ffffff')
    return buf.getvalue().decode('utf-8')


def redact_passwords(text: str) -> str:
    """Replace passwords, PINs and keys in a text. Works without an outside service."""
    redacted = re.sub(
        r'((?:password|passwd|passcode|pwd|pin|login\s*code|pass|pw)\s*(?:is|=|:|->|-)\s*)\S+',
        r'\1[REDACTED]',
        text,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(r'\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,})\b', '[REDACTED_KEY]', redacted)
    redacted = re.sub(
        r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
        '[REDACTED_PRIVATE_KEY]',
        redacted,
        flags=re.DOTALL,
    )
    return re.sub(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----', '[REDACTED_PRIVATE_KEY]', redacted)


def _totp_at(secret: str, step: int) -> str:
    padded = secret + '=' * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded.upper())
    digest = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f'{code:06d}'


def matching_totp_step(secret: str, code: str, window: int = 1) -> int | None:
    """Return the time step that the code belongs to, or None if the code is wrong."""
    cleaned = re.sub(r'[\s-]+', '', code or '')
    if not cleaned.isdigit() or len(cleaned) != 6:
        return None
    current_step = int(time.time()) // 30
    for step in range(current_step - window, current_step + window + 1):
        if hmac.compare_digest(_totp_at(secret, step), cleaned):
            return step
    return None


def detect_image_type(data: bytes) -> str | None:
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return None


def compute_audit_hash(prev_hash: str, admin_id: int, action: str, details: str, created_at: datetime) -> str:
    ts = created_at.astimezone(timezone.utc).isoformat() if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc).isoformat()
    payload = f'{prev_hash}|{admin_id}|{action}|{details}|{ts}'
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


class RateLimiter:
    def __init__(self):
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int):
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                raise HTTPException(status_code=429, detail='Too many requests. Please wait a moment and try again.')
            bucket.append(now)

    def reset(self):
        with self._lock:
            self._hits.clear()


rate_limiter = RateLimiter()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else 'unknown'
