from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, select

from accounts import FriendRequest, Message, User, get_message_text
from database import get_session
from profiles import ProfileResponse, current_user

router = APIRouter()


class Channel(SQLModel, table=True):
    __tablename__ = 'Channels'

    id: int | None = Field(default=None, primary_key=True)
    name: str


class DirectChat(SQLModel, table=True):
    __tablename__ = 'DirectChats'

    channel_id: int = Field(primary_key=True)
    user_one_id: int
    user_two_id: int


class Block(SQLModel, table=True):
    __tablename__ = 'Blocks'

    blocker_id: int = Field(primary_key=True)
    blocked_id: int = Field(primary_key=True)


class Course(SQLModel, table=True):
    __tablename__ = 'Courses'

    id: int | None = Field(default=None, primary_key=True)
    code: str
    title: str
    channel_id: int


class CourseEnrollment(SQLModel, table=True):
    __tablename__ = 'CourseEnrollments'

    user_id: int = Field(primary_key=True)
    course_id: int = Field(primary_key=True)


class UserInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_id: int


class ChannelResponse(BaseModel):
    id: int
    name: str
    direct_user_id: int | None = None
    course_code: str | None = None
    last_message: str | None = None
    last_message_at: datetime | None = None
    last_message_id: int | None = None
    member_count: int | None = None


class CourseResponse(BaseModel):
    id: int
    code: str
    title: str
    channel_id: int
    enrolled: bool


def other_user_id(chat, user_id):
    return chat.user_two_id if chat.user_one_id == user_id else chat.user_one_id


def is_blocked(user_id, other_id, session):
    return session.exec(select(Block).where(or_(
        and_(Block.blocker_id == user_id, Block.blocked_id == other_id),
        and_(Block.blocker_id == other_id, Block.blocked_id == user_id),
    ))).first() is not None


def check_channel(channel_id, user, session, sending=False):
    """Only members of a direct chat or a course can read and send there."""
    if session.get(Channel, channel_id) is None:
        raise HTTPException(status_code=404, detail='Channel not found.')
    course = session.exec(select(Course).where(Course.channel_id == channel_id)).first()
    if course is not None and user.role != 'admin':
        enrolled = session.get(CourseEnrollment, (user.id, course.id))
        if enrolled is None:
            raise HTTPException(status_code=403, detail='Enroll in this course to access its group chat.')
    chat = session.get(DirectChat, channel_id)
    if chat is None:
        return
    if user.id not in (chat.user_one_id, chat.user_two_id):
        raise HTTPException(status_code=404, detail='Channel not found.')
    if sending and is_blocked(user.id, other_user_id(chat, user.id), session):
        raise HTTPException(status_code=403, detail='You cannot message this person.')


def direct_channel(chat, user_id, session):
    other = session.get(User, other_user_id(chat, user_id))
    return ChannelResponse(id=chat.channel_id, name=other.name, direct_user_id=other.id)


def _preview_text(message: Message | None) -> str | None:
    if message is None:
        return None
    if message.deleted_at is not None:
        return 'This message was deleted'
    if message.image_path and not message.text:
        return '[Image]'
    plain = get_message_text(message)
    return plain if len(plain) <= 64 else plain[:61] + '...'


@router.get('/channels', response_model=list[ChannelResponse])
def get_channels(user: User = Depends(current_user), session: Session = Depends(get_session)):
    public = session.exec(select(Channel).where(
        Channel.id.not_in(select(DirectChat.channel_id)),
        Channel.id.not_in(select(Course.channel_id)),
    ).order_by(Channel.id)).all()
    courses = session.exec(
        select(Course)
        .join(CourseEnrollment, CourseEnrollment.course_id == Course.id)
        .where(CourseEnrollment.user_id == user.id)
        .order_by(Course.code)
    ).all()
    chats = session.exec(select(DirectChat).where(
        or_(DirectChat.user_one_id == user.id, DirectChat.user_two_id == user.id),
    ).order_by(DirectChat.channel_id)).all()

    course_counts = Counter(session.exec(select(CourseEnrollment.course_id)).all())
    items = (
        [ChannelResponse(id=channel.id, name=channel.name) for channel in public]
        + [
            ChannelResponse(
                id=c.channel_id,
                name=f'{c.code} - {c.title}',
                course_code=c.code,
                member_count=course_counts[c.id],
            )
            for c in courses
        ]
        + [direct_channel(chat, user.id, session) for chat in chats]
    )

    if items:
        channel_ids = [item.id for item in items]
        latest_ids = select(func.max(Message.id)).where(Message.channel_id.in_(channel_ids)).group_by(Message.channel_id)
        latest = session.exec(select(Message).where(Message.id.in_(latest_ids))).all()
        latest_by_channel = {message.channel_id: message for message in latest}
        for item in items:
            last = latest_by_channel.get(item.id)
            if last is not None:
                item.last_message = _preview_text(last)
                item.last_message_at = last.created_at
                item.last_message_id = last.id
    return items


@router.get('/courses', response_model=list[CourseResponse])
def get_courses(user: User = Depends(current_user), session: Session = Depends(get_session)):
    courses = session.exec(select(Course).order_by(Course.code)).all()
    enrolled_ids = set(session.exec(
        select(CourseEnrollment.course_id).where(CourseEnrollment.user_id == user.id)
    ).all())
    return [
        CourseResponse(id=c.id, code=c.code, title=c.title, channel_id=c.channel_id, enrolled=c.id in enrolled_ids)
        for c in courses
    ]


@router.post('/courses/{course_id}/enroll', response_model=ChannelResponse, status_code=201)
def enroll_course(course_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    course = session.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found.')
    # Two requests at the same moment must not fail, so a second enrolment is simply ignored.
    session.exec(insert(CourseEnrollment).values(user_id=user.id, course_id=course.id).on_conflict_do_nothing())
    session.commit()
    return ChannelResponse(id=course.channel_id, name=f'{course.code} - {course.title}', course_code=course.code)


@router.delete('/courses/{course_id}/enroll', status_code=204)
def unenroll_course(course_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    enrollment = session.get(CourseEnrollment, (user.id, course_id))
    if enrollment is None:
        raise HTTPException(status_code=404, detail='You are not enrolled in this course.')
    session.delete(enrollment)
    session.commit()


@router.post('/direct-messages', response_model=ChannelResponse)
def open_direct_chat(data: UserInput, user: User = Depends(current_user), session: Session = Depends(get_session)):
    if data.user_id == user.id:
        raise HTTPException(status_code=400, detail='You cannot message yourself.')
    one, two = sorted((user.id, data.user_id))
    friendship = session.exec(select(FriendRequest).where(
        or_(and_(FriendRequest.sender_id == one, FriendRequest.recipient_id == two),
            and_(FriendRequest.sender_id == two, FriendRequest.recipient_id == one)),
        FriendRequest.status == 'accepted',
    )).first()
    if friendship is None:
        raise HTTPException(status_code=403, detail='You can only message your friends.')
    if is_blocked(user.id, data.user_id, session):
        raise HTTPException(status_code=403, detail='You cannot message this person.')

    chat = session.exec(select(DirectChat).where(
        DirectChat.user_one_id == one, DirectChat.user_two_id == two,
    )).first()
    if chat is None:
        channel = Channel(name='direct')
        session.add(channel)
        session.flush()
        chat = DirectChat(channel_id=channel.id, user_one_id=one, user_two_id=two)
        session.add(chat)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail='Chat already exists. Refresh and try again.')
    return direct_channel(chat, user.id, session)


@router.get('/blocks', response_model=list[ProfileResponse])
def get_blocks(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return session.exec(select(User).join(Block, Block.blocked_id == User.id).where(
        Block.blocker_id == user.id,
    ).order_by(User.id)).all()


@router.post('/blocks', status_code=201)
def block_user(data: UserInput, user: User = Depends(current_user), session: Session = Depends(get_session)):
    if data.user_id == user.id:
        raise HTTPException(status_code=400, detail='You cannot block yourself.')
    blocked = session.get(User, data.user_id)
    if blocked is None or not blocked.email:
        raise HTTPException(status_code=404, detail='User not found.')
    session.add(Block(blocker_id=user.id, blocked_id=blocked.id))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail='You already blocked this person.')
    return {'blocked_id': blocked.id}


@router.delete('/blocks/{user_id}', status_code=204)
def unblock_user(user_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)):
    block = session.get(Block, (user.id, user_id))
    if block is None:
        raise HTTPException(status_code=404, detail='This person is not blocked.')
    session.delete(block)
    session.commit()
