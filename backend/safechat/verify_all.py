"""Check the running app from sign-up to course access.

Run while PostgreSQL and FastAPI (http://127.0.0.1:8014) are running:
    backend/.venv/Scripts/python.exe backend/safechat/verify_all.py
"""

import os
import sys
import time
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts
import moderation
import security

BASE = os.getenv('SAFECHAT_TEST_URL', 'http://127.0.0.1:8014')
DB = os.getenv('DATABASE_URL', 'postgresql://postgres@127.0.0.1:5433/safechat_ai').replace('+psycopg', '')
ADMIN_EMAIL = 'saif.admin@students.adu.ac.ae'
TEMP_ADMIN_PASS = 'TempVerify!Admin2026'
TEST_ID = '1099777'
TEST_EMAIL = f'{TEST_ID}@students.adu.ac.ae'
TEST_PASS = 'SafeChat!Verify2026'
NEW_PASS = 'SafeChat!Rotated2026'
TEST_COURSE = 'TST499'


def cleanup(conn):
    conn.execute('DELETE FROM "CourseEnrollments" WHERE course_id IN (SELECT id FROM "Courses" WHERE code = %s)', (TEST_COURSE,))
    ch_row = conn.execute('SELECT channel_id FROM "Courses" WHERE code = %s', (TEST_COURSE,)).fetchone()
    conn.execute('DELETE FROM "Courses" WHERE code = %s', (TEST_COURSE,))
    if ch_row:
        conn.execute('DELETE FROM "Messages" WHERE channel_id = %s', (ch_row[0],))
        conn.execute('DELETE FROM "Channels" WHERE id = %s', (ch_row[0],))
    conn.execute('DELETE FROM "CourseEnrollments" WHERE user_id IN (SELECT id FROM "Users" WHERE email = %s)', (TEST_EMAIL,))
    conn.execute('DELETE FROM "FriendRequests" WHERE sender_id IN (SELECT id FROM "Users" WHERE email = %s) OR recipient_id IN (SELECT id FROM "Users" WHERE email = %s)', (TEST_EMAIL, TEST_EMAIL))
    conn.execute('DELETE FROM "ModerationEvents" WHERE user_id IN (SELECT id FROM "Users" WHERE email = %s)', (TEST_EMAIL,))
    conn.execute('DELETE FROM "Reports" WHERE reporter_id IN (SELECT id FROM "Users" WHERE email = %s)', (TEST_EMAIL,))
    conn.execute('DELETE FROM "Messages" WHERE user_id IN (SELECT id FROM "Users" WHERE email = %s)', (TEST_EMAIL,))
    conn.execute('DELETE FROM "Sessions" WHERE user_id IN (SELECT id FROM "Users" WHERE email = %s)', (TEST_EMAIL,))
    conn.execute('DELETE FROM "Users" WHERE email = %s', (TEST_EMAIL,))
    conn.commit()


class Authenticator:
    """Gives 2FA codes and never the same one twice, because the server refuses a used code."""

    def __init__(self, secret):
        self.secret = secret
        self.step = int(time.time()) // 30 - 2

    def code(self):
        self.step = max(self.step + 1, int(time.time()) // 30 - 1)
        while self.step > int(time.time()) // 30 + 1:
            time.sleep(1)
        return security._totp_at(self.secret, self.step)


def main():
    with psycopg.connect(DB) as conn:
        old_admin = conn.execute('SELECT password_hash, totp_secret, totp_enabled, totp_last_step FROM "Users" WHERE email = %s', (ADMIN_EMAIL,)).fetchone()
        conn.execute('UPDATE "Users" SET password_hash = %s, totp_secret = NULL, totp_enabled = FALSE, totp_last_step = NULL WHERE email = %s', (accounts.hash_password(TEMP_ADMIN_PASS), ADMIN_EMAIL))
        cleanup(conn)

    try:
        with httpx.Client(base_url=BASE, timeout=25) as student, httpx.Client(base_url=BASE, timeout=25) as admin:
            # 1. Server and headers
            r = student.get('/health')
            assert r.status_code == 200 and r.json() == {'status': 'ok'}
            assert r.headers.get('x-content-type-options') == 'nosniff'
            assert r.headers.get('x-frame-options') == 'DENY'
            assert 'content-security-policy' in r.headers
            print('1. Server and security headers: OK')

            # 2. Registration
            r = student.post('/register', json={'name': 'Fake', 'student_id': '1000001', 'email': TEST_EMAIL, 'password': TEST_PASS})
            assert r.status_code == 422
            r = student.post('/register', json={'name': 'Weak', 'student_id': TEST_ID, 'email': TEST_EMAIL, 'password': 'short'})
            assert r.status_code == 422
            r = student.post('/register', json={'name': 'Verify Student', 'student_id': TEST_ID, 'email': TEST_EMAIL, 'password': TEST_PASS})
            assert r.status_code == 201 and r.json()['account_status'] == 'pending', r.text
            uid = r.json()['id']
            assert student.post('/login', json={'email': TEST_EMAIL, 'password': TEST_PASS}).status_code == 403
            print('2. Registration waits for approval: OK')

            # 3. Admin sign-in, waiting account
            assert admin.post('/login', json={'email': ADMIN_EMAIL, 'password': TEMP_ADMIN_PASS}).status_code == 200
            assert admin.get('/admin/policies').status_code == 403
            admin_codes = Authenticator(admin.post('/2fa/setup').json()['secret'])
            assert admin.post('/2fa/enable', json={'code': admin_codes.code()}).status_code == 200
            assert admin.post('/friend-requests', json={'recipient_id': uid}).status_code == 404
            print('3. Waiting account gets no friend requests: OK')

            # 4. Approval and audit log
            r = admin.patch(f'/admin/accounts/{uid}', json={'status': 'approved'})
            assert r.status_code == 200 and r.json()['account_status'] == 'approved'
            verify = admin.get('/admin/audit/verify').json()
            assert verify['valid'] is True and verify['checked'] >= 1
            with psycopg.connect(DB) as conn:
                try:
                    conn.execute('DELETE FROM "AuditLog"')
                    assert False, 'Expected PostgreSQL trigger to reject DELETE on AuditLog'
                except psycopg.errors.RaiseException:
                    conn.rollback()
            print('4. Approval and audit log: OK')

            # 5. 2FA
            assert student.post('/login', json={'email': TEST_EMAIL, 'password': TEST_PASS}).status_code == 200
            setup = student.post('/2fa/setup').json()
            assert setup['qr_svg'] and '<svg' in setup['qr_svg']
            codes = Authenticator(setup['secret'])
            code = codes.code()
            assert student.post('/2fa/enable', json={'code': code}).json()['totp_enabled'] is True
            student.post('/logout')
            r = student.post('/login', json={'email': TEST_EMAIL, 'password': TEST_PASS})
            assert r.status_code == 401 and 'Two-factor' in r.json()['detail']
            assert student.post('/login', json={'email': TEST_EMAIL, 'password': TEST_PASS, 'totp_code': code}).status_code == 401
            assert student.post('/login', json={'email': TEST_EMAIL, 'password': TEST_PASS, 'totp_code': codes.code()}).status_code == 200
            print('5. 2FA setup and sign-in: OK')

            # 6. New password, sign out everywhere
            assert student.post('/me/password', json={'current_password': TEST_PASS, 'new_password': NEW_PASS}).status_code == 204
            assert student.post('/logout-all').status_code == 204
            assert student.get('/me').status_code == 401
            assert student.post('/login', json={'email': TEST_EMAIL, 'password': NEW_PASS, 'totp_code': codes.code()}).status_code == 200
            print('6. New password and sign out on all devices: OK')

            # 7. Messages
            r = student.post('/messages', json={'channel_id': 1, 'text': 'Hello team, checking encryption!'})
            assert r.status_code == 201 and r.json()['sender_name'] == 'Verify Student'
            mid = r.json()['id']
            with psycopg.connect(DB) as conn:
                raw = conn.execute('SELECT text FROM "Messages" WHERE id = %s', (mid,)).fetchone()[0]
                assert raw.startswith('enc:v2:')
            chs = student.get('/channels').json()
            gen = next(c for c in chs if c['id'] == 1)
            assert gen['last_message'] == 'Hello team, checking encryption!'
            edited = student.patch(f'/messages/{mid}', json={'text': 'Updated lab meeting time to 4 PM'}).json()
            assert edited['text'] == 'Updated lab meeting time to 4 PM' and edited['edited_at'] is not None
            deleted = student.delete(f'/messages/{mid}').json()
            assert deleted['deleted_at'] is not None and deleted['text'] == ''
            print('7. Encrypted messages, edit and delete: OK')

            # 8. Shared password
            r = student.post('/messages', json={'channel_id': 1, 'text': 'My portal password is Secret99!'})
            assert r.status_code == 409 and 'password sharing' in r.json()['detail']
            redacted = security.redact_passwords('My portal password is Secret99!')
            assert '[REDACTED]' in redacted and 'Secret99!' not in redacted
            print('8. Password warning and removal: OK')

            # 9. Offensive text
            r = student.post('/messages', json={'channel_id': 1, 'text': 'fuck you stupid piece of shit'})
            assert r.status_code == 422
            assert moderation.arabic_offensive_score('مرحبا يا شباب') == 0.0
            assert moderation.arabic_offensive_score('انت غبي جدا') == 0.65
            assert moderation.arabic_offensive_score('ساقتلك اليوم') == 0.95
            print('9. English and Arabic checks: OK')

            # 10. Courses
            course = admin.post('/admin/courses', json={'code': TEST_COURSE, 'title': 'Verification Course'}).json()
            assert student.get('/messages', params={'channel_id': course['channel_id']}).status_code == 403
            assert student.post(f'/courses/{course["id"]}/enroll').status_code == 201
            assert student.get('/messages', params={'channel_id': course['channel_id']}).status_code == 200
            print('10. Course access: OK')
    finally:
        with psycopg.connect(DB) as conn:
            conn.execute('UPDATE "Users" SET password_hash = %s, totp_secret = %s, totp_enabled = %s, totp_last_step = %s WHERE email = %s', (*old_admin, ADMIN_EMAIL))
            cleanup(conn)

    print('\nAll 10 checks passed.')


if __name__ == '__main__':
    main()
