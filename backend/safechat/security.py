import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Request

EMAIL_PATTERN = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
STUDENT_ID_PATTERN = re.compile(r'^\d{7}$')
ENC_PREFIX = 'enc:v1:'
DEV_FALLBACK_KEY = 'safechat-local-dev-key-set-MESSAGE_ENCRYPTION_KEY-in-env'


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


def _encryption_key() -> bytes:
    raw = os.getenv('MESSAGE_ENCRYPTION_KEY') or DEV_FALLBACK_KEY
    return hashlib.sha256(raw.encode()).digest()


def encrypt_text(plaintext: str) -> str:
    if not plaintext:
        return ''
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(nonce, plaintext.encode('utf-8'), None)
    return ENC_PREFIX + base64.b64encode(nonce + ciphertext).decode('ascii')


def decrypt_text(stored: str) -> str:
    if not stored or not stored.startswith(ENC_PREFIX):
        return stored
    try:
        blob = base64.b64decode(stored[len(ENC_PREFIX):])
        nonce, ciphertext = blob[:12], blob[12:]
        return AESGCM(_encryption_key()).decrypt(nonce, ciphertext, None).decode('utf-8')
    except (ValueError, InvalidTag):
        return '[encrypted message unavailable]'


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def totp_uri(secret: str, email: str, issuer: str = 'SafeChat AI') -> str:
    label = quote(f'{issuer}:{email}')
    return f'otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits=6&period=30'


def _totp_at(secret: str, step: int) -> str:
    padded = secret + '=' * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded.upper())
    digest = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f'{code:06d}'


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    cleaned = re.sub(r'[\s-]+', '', code or '')
    if not cleaned.isdigit() or len(cleaned) != 6:
        return False
    current_step = int(time.time()) // 30
    return any(
        hmac.compare_digest(_totp_at(secret, current_step + delta), cleaned)
        for delta in range(-window, window + 1)
    )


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
