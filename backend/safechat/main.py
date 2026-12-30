import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import DataError, IntegrityError
from sqlmodel import Session, select

from accounts import Message, User, get_message_text, set_message_text
from admin import Report
from admin import router as admin_router
from database import get_session
from direct_messages import check_channel
from direct_messages import router as direct_messages_router
from moderation import ModerationEvent, Policy, check_image, check_text, local_offensive_score, rewrite
from profiles import current_user, router
from security import check_encryption_key, detect_image_type, rate_limiter

DEFAULT_ORIGINS = [
    'http://localhost:5173',
    'http://127.0.0.1:5173',
    'http://localhost',
    'https://localhost',
    'capacitor://localhost',
]
EXTRA_ORIGINS = [o.strip() for o in os.getenv('CORS_ORIGINS', '').split(',') if o.strip()]
ORIGINS = DEFAULT_ORIGINS + EXTRA_ORIGINS
UPLOAD_DIR = Path(os.getenv('UPLOAD_DIR', Path(__file__).parent / 'uploads'))
IMAGE_TYPES = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp'}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
UNCHECKED_NOTICE = 'This {} could not be checked for safety right now. You can still send it, and an admin will see that it was not checked.'
NOTICES = {
    'message': ('This message was blocked for {}. Please change it.',
                'This message was flagged for {}. Edit it, use Safe Rewrite, or send it anyway.'),
    'image': ('This image was blocked for {}. Please choose another image.',
              'This image was flagged for {}. Choose another image or send it anyway.'),
}

check_encryption_key()
# Load the language model now, so that the first message does not have to wait for it.
local_offensive_score('hello')

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_credentials=True,
    allow_methods=['GET', 'POST', 'PATCH', 'DELETE'],
    allow_headers=['Content-Type'],
)

app.include_router(router)
app.include_router(direct_messages_router)
app.include_router(admin_router)


@app.middleware('http')
async def check_origin_and_headers(request: Request, call_next):
    origin = request.headers.get('origin')
    if request.method in ('POST', 'PATCH', 'DELETE') and origin and origin not in ORIGINS:
        return JSONResponse(status_code=403, content={'detail': 'Origin is not allowed.'})
    response = await call_next(request)
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'no-referrer')
    response.headers.setdefault(
        'Content-Security-Policy',
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'",
    )
    return response


@app.exception_handler(DataError)
def refuse_impossible_value(request: Request, error: DataError):
    """PostgreSQL cannot store a null character or a number that is too large. That is a wrong request, not a server error."""
    return JSONResponse(status_code=422, content={'detail': 'A value is too large or contains a character that cannot be stored.'})


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    channel_id: int
    text: str = Field(min_length=1)
    confirm: bool = False


class MessageEditRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1)
    confirm: bool = False


class MessageResponse(BaseModel):
    id: int
    user_id: int
    sender_name: str
    channel_id: int
    text: str
    image_path: str | None
    created_at: datetime
    edited_at: datetime | None = None
    deleted_at: datetime | None = None


class TextMessage(BaseModel):
    text: str = Field(min_length=1)


class ClassifyResponse(BaseModel):
    decision: str
    category: str | None
    score: float | None


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    message_id: int
    reason: str = Field(min_length=1, max_length=300)

    @field_validator('reason')
    @classmethod
    def valid_reason(cls, value):
        if not value.strip():
            raise ValueError('Reason cannot be blank.')
        return value.strip()


def apply_decision(result, kind, confirm, user, channel_id, session):
    """Stop blocked content, and ask before sending warned or unchecked content. Return the event to log, if any."""
    decision, category, score = result
    content_type = 'link' if category in ('unsafe link', 'link') else 'image' if kind == 'image' else 'text'
    event = ModerationEvent(user_id=user.id, channel_id=channel_id, decision=decision, content_type=content_type,
                            category=None if decision == 'unchecked' else category, score=score)
    blocked_notice, warning_notice = NOTICES[kind]
    if decision == 'block':
        session.add(event)
        session.commit()
        raise HTTPException(status_code=422, detail=blocked_notice.format(category))
    if decision == 'warn' and not confirm:
        raise HTTPException(status_code=409, detail=warning_notice.format(category))
    if decision == 'unchecked' and not confirm:
        raise HTTPException(status_code=409, detail=UNCHECKED_NOTICE.format(category))
    return None if decision == 'allow' else event


def to_message_response(message: Message, sender_name: str) -> MessageResponse:
    deleted = message.deleted_at is not None
    return MessageResponse(
        id=message.id,
        user_id=message.user_id,
        sender_name=sender_name,
        channel_id=message.channel_id,
        text='' if deleted else get_message_text(message),
        image_path=None if deleted else message.image_path,
        created_at=message.created_at,
        edited_at=message.edited_at,
        deleted_at=message.deleted_at,
    )


def save_message(message, event, sender_name, session):
    session.add(message)
    session.flush()
    if event is not None:
        event.message_id = message.id
        session.add(event)
    session.commit()
    session.refresh(message)
    return to_message_response(message, sender_name)


@app.get('/health')
async def health():
    return {'status': 'ok'}


@app.post('/classify', response_model=ClassifyResponse)
def classify(message: TextMessage, user: User = Depends(current_user), session: Session = Depends(get_session)):
    rate_limiter.check(f'classify:{user.id}', limit=30, window_seconds=60)
    decision, category, score = check_text(message.text, session.exec(select(Policy)).all())
    return ClassifyResponse(decision=decision, category=category, score=score)


@app.post('/rewrite', response_model=TextMessage)
def safe_rewrite(message: TextMessage, user: User = Depends(current_user)):
    rate_limiter.check(f'rewrite:{user.id}', limit=15, window_seconds=60)
    try:
        return TextMessage(text=rewrite(message.text))
    except (KeyError, httpx.HTTPError):
        raise HTTPException(status_code=503, detail='Safe Rewrite is not available right now.')


@app.post('/messages', response_model=MessageResponse, status_code=201)
def create_message(message: MessageRequest, user: User = Depends(current_user), session: Session = Depends(get_session)):
    rate_limiter.check(f'msg:{user.id}', limit=30, window_seconds=60)
    if not message.text.strip():
        raise HTTPException(status_code=422, detail='Message cannot be blank.')
    check_channel(message.channel_id, user, session, sending=True)

    result = check_text(message.text, session.exec(select(Policy)).all())
    event = apply_decision(result, 'message', message.confirm, user, message.channel_id, session)
    saved = Message(channel_id=message.channel_id, text='', user_id=user.id)
    session.add(saved)
    session.flush()
    set_message_text(saved, message.text)
    return save_message(saved, event, user.name, session)


@app.patch('/messages/{message_id}', response_model=MessageResponse)
def edit_message(message_id: int, data: MessageEditRequest, user: User = Depends(current_user),
                 session: Session = Depends(get_session)):
    rate_limiter.check(f'msg:{user.id}', limit=30, window_seconds=60)
    if not data.text.strip():
        raise HTTPException(status_code=422, detail='Message cannot be blank.')
    message = session.get(Message, message_id)
    if message is None or message.deleted_at is not None:
        raise HTTPException(status_code=404, detail='Message not found.')
    if message.user_id != user.id:
        raise HTTPException(status_code=403, detail='You can only edit your own messages.')
    if message.image_path and not message.text:
        raise HTTPException(status_code=400, detail='Image messages cannot be edited.')
    check_channel(message.channel_id, user, session, sending=True)

    result = check_text(data.text, session.exec(select(Policy)).all())
    event = apply_decision(result, 'message', data.confirm, user, message.channel_id, session)
    set_message_text(message, data.text)
    message.edited_at = datetime.now(timezone.utc)
    return save_message(message, event, user.name, session)


@app.delete('/messages/{message_id}', response_model=MessageResponse)
def delete_message(message_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    message = session.get(Message, message_id)
    if message is None or message.deleted_at is not None:
        raise HTTPException(status_code=404, detail='Message not found.')
    check_channel(message.channel_id, user, session)
    if message.user_id != user.id and user.role != 'admin':
        raise HTTPException(status_code=403, detail='You can only delete your own messages.')
    if message.image_path:
        old_file = UPLOAD_DIR / message.image_path
        if old_file.is_file():
            old_file.unlink(missing_ok=True)
        message.image_path = None
    message.text = ''
    message.deleted_at = datetime.now(timezone.utc)
    session.add(message)
    session.commit()
    session.refresh(message)
    sender = session.get(User, message.user_id)
    return to_message_response(message, sender.name if sender else f'User {message.user_id}')


@app.post('/messages/image', response_model=MessageResponse, status_code=201)
def send_image(channel_id: int = Form(), image: UploadFile = File(), confirm: bool = Form(False),
               user: User = Depends(current_user), session: Session = Depends(get_session)):
    rate_limiter.check(f'img:{user.id}', limit=10, window_seconds=60)
    check_channel(channel_id, user, session, sending=True)
    if image.content_type not in IMAGE_TYPES:
        raise HTTPException(status_code=422, detail='Choose a PNG, JPEG, GIF or WebP image.')
    data = image.file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail='Images must be 5 MB or smaller.')
    actual_type = detect_image_type(data)
    if actual_type is None or actual_type != image.content_type:
        raise HTTPException(status_code=422, detail='File content does not match a valid PNG, JPEG, GIF or WebP image.')

    result = check_image(data, image.content_type, session.exec(select(Policy)).all())
    event = apply_decision(result, 'image', confirm, user, channel_id, session)
    name = secrets.token_hex(16) + IMAGE_TYPES[image.content_type]
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOAD_DIR / name).write_bytes(data)
    return save_message(Message(channel_id=channel_id, text='', image_path=name, user_id=user.id), event, user.name, session)


@app.get('/messages', response_model=list[MessageResponse])
def get_messages(channel_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    check_channel(channel_id, user, session)
    rows = session.exec(
        select(Message, User.name)
        .join(User, User.id == Message.user_id)
        .where(Message.channel_id == channel_id)
        .order_by(Message.id)
    ).all()
    return [to_message_response(m, name) for m, name in rows]


@app.get('/images/{name}')
def get_image(name: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    if Path(name).name != name:
        raise HTTPException(status_code=404, detail='Image not found.')
    message = session.exec(select(Message).where(Message.image_path == name)).first()
    if message is None or message.deleted_at is not None:
        raise HTTPException(status_code=404, detail='Image not found.')
    check_channel(message.channel_id, user, session)
    path = UPLOAD_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail='Image not found.')
    return FileResponse(path)


@app.post('/reports', status_code=201)
def report_message(data: ReportRequest, user: User = Depends(current_user), session: Session = Depends(get_session)):
    message = session.get(Message, data.message_id)
    if message is None or message.deleted_at is not None:
        raise HTTPException(status_code=404, detail='Message not found.')
    check_channel(message.channel_id, user, session)
    if message.user_id == user.id:
        raise HTTPException(status_code=400, detail='You cannot report your own message.')
    report = Report(reporter_id=user.id, message_id=message.id, reason=data.reason)
    session.add(report)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail='You already reported this message.')
    return {'id': report.id, 'status': report.status}
