import hashlib
import hmac
import secrets
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Column, DateTime
from sqlmodel import Field, SQLModel

from security import DecryptionError, decrypt_text, encrypt_text


class User(SQLModel, table=True):
    __tablename__ = 'Users'

    id: int | None = Field(default=None, primary_key=True)
    name: str
    email: str | None = None
    bio: str = ''
    password_hash: str | None = None
    role: str = 'student'
    student_id: str | None = None
    account_status: str = 'pending'
    totp_secret: str | None = None
    totp_enabled: bool = False
    totp_last_step: int | None = Field(default=None, sa_column=Column(BigInteger, nullable=True))


class Message(SQLModel, table=True):
    __tablename__ = 'Messages'

    id: int | None = Field(default=None, primary_key=True)
    user_id: int
    channel_id: int
    text: str
    image_path: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc),
                                 sa_column=Column(DateTime(timezone=True), nullable=False))
    edited_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    deleted_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))


class LoginSession(SQLModel, table=True):
    __tablename__ = 'Sessions'

    token_hash: str = Field(primary_key=True)
    user_id: int
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))


class FriendRequest(SQLModel, table=True):
    __tablename__ = 'FriendRequests'

    id: int | None = Field(default=None, primary_key=True)
    sender_id: int
    recipient_id: int
    status: str = 'pending'


def message_context(message_id, channel_id):
    return f'message:{message_id}:channel:{channel_id}'


def totp_context(user_id):
    return f'user:{user_id}:totp'


def set_message_text(message, plaintext):
    """The message needs its id first, because the id is part of the encryption check."""
    message.text = encrypt_text(plaintext, message_context(message.id, message.channel_id))


def get_message_text(message):
    try:
        return decrypt_text(message.text, message_context(message.id, message.channel_id))
    except DecryptionError:
        return '[message could not be verified]'


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000)
    return f'pbkdf2_sha256$600000${salt}${digest.hex()}'


def verify_password(password, stored):
    if not stored:
        return False
    try:
        algorithm, rounds, salt, expected = stored.split('$')
        if algorithm != 'pbkdf2_sha256':
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()
