"""Tests run on a separate database called safechat_test, which is deleted and rebuilt each time.

    pip install pytest
    pytest backend/tests

Set TEST_PG_URL if PostgreSQL is not at postgres@127.0.0.1:5433.
"""

import base64
import os
import re
import secrets
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / 'backend' / 'safechat'
SERVER = os.getenv('TEST_PG_URL', 'postgresql://postgres@127.0.0.1:5433')
DB_URL = f'{SERVER}/safechat_test'
PASSWORD = 'Test!Password2026'

os.environ['DATABASE_URL'] = DB_URL.replace('postgresql://', 'postgresql+psycopg://')
os.environ['MESSAGE_ENCRYPTION_KEY'] = base64.b64encode(secrets.token_bytes(32)).decode()
os.environ.pop('OPENAI_API_KEY', None)
os.environ.pop('SAFE_BROWSING_API_KEY', None)
sys.path.insert(0, str(APP_DIR))


@pytest.fixture(scope='session', autouse=True)
def database():
    with psycopg.connect(f'{SERVER}/postgres', autocommit=True) as conn:
        conn.execute('DROP DATABASE IF EXISTS safechat_test WITH (FORCE)')
        conn.execute('CREATE DATABASE safechat_test')
    compose = (ROOT / 'docker-compose.yml').read_text(encoding='utf-8')
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        for name in re.findall(r'\./database/(\w+\.sql):/docker-entrypoint', compose):
            conn.execute((ROOT / 'database' / name).read_text(encoding='utf-8'))


@pytest.fixture
def db():
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        yield conn


@pytest.fixture
def new_client():
    from fastapi.testclient import TestClient

    import main
    from security import rate_limiter

    rate_limiter.reset()
    return lambda: TestClient(main.app)


def sign_in(db, client, email):
    """Give a seeded account the test password, turn its 2FA off, and sign in."""
    import accounts

    db.execute('UPDATE "Users" SET password_hash = %s, totp_enabled = FALSE, totp_secret = NULL WHERE email = %s',
               (accounts.hash_password(PASSWORD), email))
    assert client.post('/login', json={'email': email, 'password': PASSWORD}).status_code == 200
    return client


@pytest.fixture
def student(db, new_client):
    return sign_in(db, new_client(), '1089229@students.adu.ac.ae')


@pytest.fixture
def classmate(db, new_client):
    return sign_in(db, new_client(), '1082602@students.adu.ac.ae')


@pytest.fixture
def outsider(db, new_client):
    return sign_in(db, new_client(), '1075919@students.adu.ac.ae')


@pytest.fixture
def friends(db):
    """Make student and classmate friends for one test and return the classmate's ID."""
    first, second = (db.execute('SELECT id FROM "Users" WHERE email = %s', (f'{number}@students.adu.ac.ae',)).fetchone()[0]
                     for number in (1089229, 1082602))
    db.execute('DELETE FROM "FriendRequests"')
    db.execute('INSERT INTO "FriendRequests" (sender_id, recipient_id, status) VALUES (%s, %s, \'accepted\')', (first, second))
    yield second
    db.execute('DELETE FROM "FriendRequests"')


@pytest.fixture
def admin(db, new_client):
    """An admin who has signed in but has not turned 2FA on."""
    return sign_in(db, new_client(), 'saif.admin@students.adu.ac.ae')


@pytest.fixture
def admin_2fa(admin):
    import time

    import security

    secret = admin.post('/2fa/setup').json()['secret']
    code = security._totp_at(secret, int(time.time()) // 30)
    assert admin.post('/2fa/enable', json={'code': code}).status_code == 200
    return admin
