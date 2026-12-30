"""Recovery for an admin who lost the authenticator. Run on the server only."""

import sys

from sqlalchemy import delete
from sqlmodel import Session, select

from accounts import LoginSession, User
from admin import record
from database import engine


def main(email):
    with Session(engine) as session:
        user = session.exec(select(User).where(User.email == email.strip().lower())).first()
        if user is None or user.role != 'admin':
            raise SystemExit('No admin account has this email.')
        user.totp_enabled = False
        user.totp_secret = None
        session.add(user)
        session.exec(delete(LoginSession).where(LoginSession.user_id == user.id))
        record(session, user, 'reset 2FA', f'2FA reset on the server for {user.email}')
        session.commit()
        print(f'2FA reset for {email}. The admin must sign in and set it up again.')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python reset_admin_2fa.py <admin email>')
    main(sys.argv[1])
