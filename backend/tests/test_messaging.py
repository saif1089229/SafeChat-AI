"""Everyday actions: social features, images, reports, passwords and admin settings."""

import pytest
from conftest import PASSWORD

PNG = b'\x89PNG\r\n\x1a\n' + bytes(32)


@pytest.fixture(autouse=True)
def uploads(monkeypatch, tmp_path):
    import main

    monkeypatch.setattr(main, 'UPLOAD_DIR', tmp_path)
    return tmp_path


def upload(client, data=PNG, name='photo.png', content_type='image/png'):
    return client.post('/messages/image', data={'channel_id': 1, 'confirm': 'true'}, files={'image': (name, data, content_type)})


def test_blocking_stops_direct_messages_until_unblocked(student, classmate, friends):
    chat = student.post('/direct-messages', json={'user_id': friends}).json()['id']
    assert student.post('/blocks', json={'user_id': friends}).status_code == 201
    assert classmate.post('/messages', json={'channel_id': chat, 'text': 'Hello'}).status_code == 403
    assert student.delete(f'/blocks/{friends}').status_code == 204
    assert classmate.post('/messages', json={'channel_id': chat, 'text': 'Hello'}).status_code == 201


def test_image_can_be_sent_opened_and_deleted(student, uploads):
    sent = upload(student).json()
    assert student.get(f'/images/{sent["image_path"]}').content == PNG
    assert student.delete(f'/messages/{sent["id"]}').status_code == 200
    assert student.get(f'/images/{sent["image_path"]}').status_code == 404
    assert list(uploads.iterdir()) == []


def test_wrong_or_large_files_are_refused(student):
    assert upload(student, b'<?php echo 1; ?>').status_code == 422
    assert upload(student, b'plain text', 'notes.txt', 'text/plain').status_code == 422
    assert upload(student, PNG + bytes(5 * 1024 * 1024)).status_code == 413


@pytest.mark.parametrize('name', ['..%2F..%2Fmain.py', '..%5Cmain.py', 'missing.png'])
def test_only_shared_images_can_be_opened(student, name):
    assert student.get(f'/images/{name}').status_code == 404


def test_message_can_be_reported_once_and_reviewed(student, classmate, admin_2fa):
    message = classmate.post('/messages', json={'channel_id': 1, 'text': 'Please send me the notes'}).json()['id']
    report = {'message_id': message, 'reason': 'Test report'}
    first = student.post('/reports', json=report)
    assert first.status_code == 201
    assert student.post('/reports', json=report).status_code == 409
    shown = next(row for row in admin_2fa.get('/admin/reports').json() if row['id'] == first.json()['id'])
    assert shown['message_text'] == 'Please send me the notes'
    assert admin_2fa.patch(f'/admin/reports/{shown["id"]}', json={'status': 'reviewed'}).status_code == 200


def test_blocked_text_is_not_stored(student, db):
    before = db.execute('SELECT count(*) FROM "Messages"').fetchone()[0]
    assert student.post('/messages', json={'channel_id': 1, 'text': 'fuck you stupid piece of shit'}).status_code == 422
    assert db.execute('SELECT count(*) FROM "Messages"').fetchone()[0] == before
    assert db.execute('SELECT decision, message_id FROM "ModerationEvents" ORDER BY id DESC LIMIT 1').fetchone() == ('block', None)


def test_changed_policy_applies_to_the_next_message(student, admin_2fa):
    policy = next(row for row in admin_2fa.get('/admin/policies').json() if row['name'] == 'password sharing')
    message = {'channel_id': 1, 'text': 'My portal password is Secret99!'}
    assert student.post('/messages', json=message).status_code == 409
    path = f'/admin/policies/{policy["id"]}'
    assert admin_2fa.patch(path, json={'warn_threshold': 0.5, 'block_threshold': 0.9}).status_code == 200
    assert student.post('/messages', json=message).status_code == 422
    assert admin_2fa.patch(path, json={'warn_threshold': 0.5, 'block_threshold': None}).status_code == 200


def test_audit_chain_is_valid_after_admin_actions(admin_2fa, db):
    db.execute('ALTER TABLE "AuditLog" DISABLE TRIGGER USER')
    db.execute('DELETE FROM "AuditLog"')
    db.execute('ALTER TABLE "AuditLog" ENABLE TRIGGER USER')
    for status in ('rejected', 'approved'):
        assert admin_2fa.patch('/admin/accounts/3', json={'status': status}).status_code == 200
    assert admin_2fa.get('/admin/audit/verify').json()['valid'] is True
    db.execute('ALTER TABLE "AuditLog" DISABLE TRIGGER USER')
    db.execute('UPDATE "AuditLog" SET details = \'changed\' WHERE id = (SELECT min(id) FROM "AuditLog")')
    assert admin_2fa.get('/admin/audit/verify').json()['valid'] is False
    db.execute('DELETE FROM "AuditLog"')
    db.execute('ALTER TABLE "AuditLog" ENABLE TRIGGER USER')


def test_new_password_replaces_the_old_one_and_ends_sessions(student, new_client):
    other = new_client()
    account = {'email': '1089229@students.adu.ac.ae', 'password': PASSWORD}
    assert other.post('/login', json=account).status_code == 200
    change = {'current_password': PASSWORD, 'new_password': 'Another!Password2026'}
    assert student.post('/me/password', json=change).status_code == 204
    assert other.get('/me').status_code == 401
    assert new_client().post('/login', json=account).status_code == 401
