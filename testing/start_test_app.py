"""Start a separate test copy of SafeChat. It never touches the real database safechat_ai.

It makes the empty database safechat_sessions, adds one test administrator and starts the backend on port 8014.
All limits are on, as in normal use. The accounts for the test are written to testing/.tmp/accounts.json.
"""

import base64
import json
import os
import re
import secrets
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(__file__).resolve().parent / '.tmp'
TMP.mkdir(exist_ok=True)
SERVER = os.getenv('TEST_PG', 'postgresql://postgres@127.0.0.1:5434')

os.environ['DATABASE_URL'] = SERVER.replace('postgresql:', 'postgresql+psycopg:') + '/safechat_sessions'
os.environ['MESSAGE_ENCRYPTION_KEY'] = base64.b64encode(secrets.token_bytes(32)).decode()
os.environ['OPENAI_API_KEY'] = os.environ['SAFE_BROWSING_API_KEY'] = ''
os.environ['UPLOAD_DIR'] = str(TMP / 'uploads')
sys.path.insert(0, str(ROOT / 'backend' / 'safechat'))

import accounts  # noqa: E402

PEOPLE = [('Test Admin', 'test.admin@students.adu.ac.ae', None, 'admin')]
if '--android' in sys.argv:
    PEOPLE += [('Android Tester', '9000010@students.adu.ac.ae', '9000010', 'student'),
               ('Second Tester', '9000011@students.adu.ac.ae', '9000011', 'student')]

with psycopg.connect(SERVER + '/postgres', autocommit=True) as conn:
    conn.execute('DROP DATABASE IF EXISTS safechat_sessions WITH (FORCE)')
    conn.execute('CREATE DATABASE safechat_sessions')
saved = {}
with psycopg.connect(SERVER + '/safechat_sessions', autocommit=True) as conn:
    compose = (ROOT / 'docker-compose.yml').read_text(encoding='utf-8')
    for name in re.findall(r'\./database/(\w+\.sql):/docker', compose):
        conn.execute((ROOT / 'database' / name).read_text(encoding='utf-8'))
    for name, email, student_id, role in PEOPLE:
        saved[email] = 'T1!' + secrets.token_urlsafe(12)
        conn.execute('INSERT INTO "Users" (name, email, student_id, role, account_status, password_hash) '
                     "VALUES (%s, %s, %s, %s, 'approved', %s)",
                     (name, email, student_id, role, accounts.hash_password(saved[email])))
(TMP / 'accounts.json').write_text(json.dumps(saved, indent=1), encoding='utf-8')

import main  # noqa: E402

if __name__ == '__main__':
    import uvicorn

    uvicorn.run(main.app, host=os.getenv('TEST_HOST', '127.0.0.1'), port=8014)
