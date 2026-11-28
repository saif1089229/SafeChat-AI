import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from accounts import FriendRequest, LoginSession, User, hash_password, token_hash, verify_password
from database import get_session
from security import (
    client_ip,
    decrypt_text,
    encrypt_text,
    generate_totp_secret,
    rate_limiter,
    totp_uri,
    validate_email,
    validate_password,
    validate_student_id,
    verify_totp,
)

router = APIRouter()


class ProfileResponse(BaseModel):
    id: int
    name: str
    email: str
    bio: str
    role: str
    student_id: str | None = None
    account_status: str = 'approved'
    totp_enabled: bool = False


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=100)
    bio: str = Field(default='', max_length=300)

    @field_validator('name')
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError('Name cannot be blank.')
        return value.strip()


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=100)
    student_id: str = Field(min_length=7, max_length=12)
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=1024)

    @field_validator('name')
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError('Name cannot be blank.')
        return value.strip()

    @field_validator('email')
    @classmethod
    def valid_email(cls, value):
        return validate_email(value)

    @field_validator('password')
    @classmethod
    def valid_password(cls, value):
        return validate_password(value)

    @model_validator(mode='after')
    def check_student_id(self):
        self.student_id = validate_student_id(self.student_id, self.email)
        return self


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    totp_code: str | None = Field(default=None, max_length=12)


class TotpSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class TotpCodeInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=6, max_length=12)


class TotpDisableInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=1, max_length=1024)
    code: str = Field(min_length=6, max_length=12)


class FriendRequestInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    recipient_id: int


class FriendRequestResponse(BaseModel):
    id: int
    sender_id: int
    recipient_id: int
    status: str


def issue_session(user: User, request: Request, response: Response, session: Session):
    now = datetime.now(timezone.utc)
    session.exec(delete(LoginSession).where(LoginSession.expires_at <= now))
    previous = request.cookies.get('safechat_session')
    if previous:
        session.exec(delete(LoginSession).where(LoginSession.token_hash == token_hash(previous)))
    token = secrets.token_urlsafe(32)
    session.add(LoginSession(token_hash=token_hash(token), user_id=user.id, expires_at=now + timedelta(hours=8)))
    session.commit()
    response.set_cookie('safechat_session', token, httponly=True, samesite='strict',
                        secure=os.getenv('COOKIE_SECURE') == 'true', max_age=8 * 60 * 60)


def current_user(request: Request, session: Session = Depends(get_session)):
    token = request.cookies.get('safechat_session')
    record = session.get(LoginSession, token_hash(token)) if token else None
    expires = record.expires_at if record else None
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires is None or expires <= datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail='Please sign in.')
    user = session.get(User, record.user_id)
    if user is None or not user.email or user.account_status != 'approved':
        raise HTTPException(status_code=401, detail='Please sign in.')
    return user


@router.post('/register', response_model=ProfileResponse, status_code=201)
def register(data: RegisterRequest, request: Request, response: Response, session: Session = Depends(get_session)):
    rate_limiter.check(f'register:{client_ip(request)}', limit=5, window_seconds=900)
    status = 'approved' if os.getenv('AUTO_APPROVE_ACCOUNTS') == 'true' else 'pending'
    user = User(
        name=data.name,
        email=data.email,
        student_id=data.student_id,
        password_hash=hash_password(data.password),
        role='student',
        account_status=status,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail='An account with this email or student ID already exists.')
    session.refresh(user)
    if status == 'approved':
        issue_session(user, request, response, session)
    return user


@router.post('/login', response_model=ProfileResponse)
def login(data: LoginRequest, request: Request, response: Response, session: Session = Depends(get_session)):
    rate_limiter.check(f'login:{client_ip(request)}', limit=10, window_seconds=300)
    user = session.exec(select(User).where(User.email == data.email.strip().lower())).first()
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail='Email or password is incorrect.')
    if user.account_status == 'pending':
        raise HTTPException(status_code=403, detail='Your account is pending admin approval.')
    if user.account_status == 'rejected':
        raise HTTPException(status_code=403, detail='Your account registration was not approved.')
    if user.totp_enabled:
        if not data.totp_code:
            raise HTTPException(status_code=401, detail='Two-factor authentication code required.')
        secret = decrypt_text(user.totp_secret or '')
        if not secret or not verify_totp(secret, data.totp_code):
            raise HTTPException(status_code=401, detail='Invalid two-factor authentication code.')
    issue_session(user, request, response, session)
    return user


@router.post('/logout', status_code=204)
def logout(request: Request, response: Response, session: Session = Depends(get_session)):
    token = request.cookies.get('safechat_session')
    if token:
        session.exec(delete(LoginSession).where(LoginSession.token_hash == token_hash(token)))
        session.commit()
    response.delete_cookie('safechat_session', httponly=True, samesite='strict')


@router.post('/2fa/setup', response_model=TotpSetupResponse)
def setup_2fa(user: User = Depends(current_user), session: Session = Depends(get_session)):
    if user.totp_enabled:
        raise HTTPException(status_code=409, detail='Two-factor authentication is already enabled.')
    secret = generate_totp_secret()
    user.totp_secret = encrypt_text(secret)
    session.add(user)
    session.commit()
    return TotpSetupResponse(secret=secret, otpauth_uri=totp_uri(secret, user.email))


@router.post('/2fa/enable', response_model=ProfileResponse)
def enable_2fa(data: TotpCodeInput, request: Request, user: User = Depends(current_user),
               session: Session = Depends(get_session)):
    rate_limiter.check(f'2fa:{user.id}:{client_ip(request)}', limit=10, window_seconds=300)
    if user.totp_enabled:
        raise HTTPException(status_code=409, detail='Two-factor authentication is already enabled.')
    if not user.totp_secret:
        raise HTTPException(status_code=400, detail='Start 2FA setup first.')
    secret = decrypt_text(user.totp_secret)
    if not verify_totp(secret, data.code):
        raise HTTPException(status_code=400, detail='Invalid authentication code. Check your authenticator app.')
    user.totp_enabled = True
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.post('/2fa/disable', response_model=ProfileResponse)
def disable_2fa(data: TotpDisableInput, request: Request, user: User = Depends(current_user),
                session: Session = Depends(get_session)):
    rate_limiter.check(f'2fa:{user.id}:{client_ip(request)}', limit=10, window_seconds=300)
    if not user.totp_enabled:
        raise HTTPException(status_code=400, detail='Two-factor authentication is not enabled.')
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail='Password is incorrect.')
    secret = decrypt_text(user.totp_secret or '')
    if not verify_totp(secret, data.code):
        raise HTTPException(status_code=400, detail='Invalid authentication code.')
    user.totp_enabled = False
    user.totp_secret = None
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.get('/me', response_model=ProfileResponse)
def get_profile(user: User = Depends(current_user)):
    return user


@router.patch('/me', response_model=ProfileResponse)
def update_profile(data: ProfileUpdate, user: User = Depends(current_user), session: Session = Depends(get_session)):
    user.name, user.bio = data.name, data.bio
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.get('/users', response_model=list[ProfileResponse])
def get_users(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return session.exec(
        select(User).where(User.email.is_not(None), User.account_status == 'approved').order_by(User.id)
    ).all()


@router.post('/friend-requests', response_model=FriendRequestResponse, status_code=201)
def send_request(data: FriendRequestInput, user: User = Depends(current_user), session: Session = Depends(get_session)):
    if data.recipient_id == user.id:
        raise HTTPException(status_code=400, detail='You cannot add yourself.')
    recipient = session.get(User, data.recipient_id)
    if recipient is None or not recipient.email:
        raise HTTPException(status_code=404, detail='User not found.')
    record = FriendRequest(sender_id=user.id, recipient_id=recipient.id)
    session.add(record)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail='A request or friendship already exists.')
    session.refresh(record)
    return record


@router.get('/friend-requests', response_model=list[FriendRequestResponse])
def get_requests(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return session.exec(select(FriendRequest).where(
        or_(FriendRequest.sender_id == user.id, FriendRequest.recipient_id == user.id),
        FriendRequest.status == 'pending',
    ).order_by(FriendRequest.id)).all()


def recipient_request(request_id, user, session):
    record = session.get(FriendRequest, request_id)
    if record is None:
        raise HTTPException(status_code=404, detail='Request not found.')
    if record.recipient_id != user.id:
        raise HTTPException(status_code=403, detail='Only the recipient can respond.')
    if record.status != 'pending':
        raise HTTPException(status_code=409, detail='Request is already accepted.')


@router.post('/friend-requests/{request_id}/accept', response_model=FriendRequestResponse)
def accept_request(request_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    recipient_request(request_id, user, session)
    result = session.exec(update(FriendRequest).where(
        FriendRequest.id == request_id, FriendRequest.status == 'pending',
    ).values(status='accepted'))
    if not result.rowcount:
        raise HTTPException(status_code=409, detail='Request has changed. Refresh and try again.')
    session.commit()
    return session.get(FriendRequest, request_id)


@router.delete('/friend-requests/{request_id}', status_code=204)
def decline_request(request_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    recipient_request(request_id, user, session)
    result = session.exec(delete(FriendRequest).where(
        FriendRequest.id == request_id, FriendRequest.status == 'pending',
    ))
    if not result.rowcount:
        raise HTTPException(status_code=409, detail='Request has changed. Refresh and try again.')
    session.commit()


@router.get('/friends', response_model=list[ProfileResponse])
def get_friends(user: User = Depends(current_user), session: Session = Depends(get_session)):
    records = session.exec(select(FriendRequest).where(
        or_(FriendRequest.sender_id == user.id, FriendRequest.recipient_id == user.id),
        FriendRequest.status == 'accepted',
    )).all()
    ids = [record.recipient_id if record.sender_id == user.id else record.sender_id for record in records]
    return session.exec(select(User).where(User.id.in_(ids)).order_by(User.id)).all() if ids else []
