import base64
import hashlib
import os
import secrets

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

UNVERIFIED = '[message could not be verified]'
OLD_TEXT_KEY = 'old text key'


def send(client, text):
    reply = client.post('/messages', json={'channel_id': 1, 'text': text})
    assert reply.status_code == 201
    return reply.json()['id']


def shown(client, message_id):
    return {m['id']: m['text'] for m in client.get('/messages', params={'channel_id': 1}).json()}[message_id]


def stored(db, message_id):
    return db.execute('SELECT text FROM "Messages" WHERE id = %s', (message_id,)).fetchone()[0]


def overwrite(db, message_id, value):
    db.execute('UPDATE "Messages" SET text = %s WHERE id = %s', (value, message_id))


def old_format(text):
    nonce = secrets.token_bytes(12)
    key = hashlib.sha256(OLD_TEXT_KEY.encode()).digest()
    return 'enc:v1:' + base64.b64encode(nonce + AESGCM(key).encrypt(nonce, text.encode(), None)).decode()


@pytest.fixture
def clean_messages(db):
    db.execute('DELETE FROM "ModerationEvents"')
    db.execute('DELETE FROM "Messages"')


def test_message_is_encrypted_and_readable(student, db):
    message_id = send(student, 'Meeting at four')
    assert stored(db, message_id).startswith('enc:v2:')
    assert shown(student, message_id) == 'Meeting at four'


def test_edited_message_is_readable(student):
    message_id = send(student, 'Meeting at four')
    student.patch(f'/messages/{message_id}', json={'text': 'Meeting at five'})
    assert shown(student, message_id) == 'Meeting at five'


def test_text_moved_to_another_message_is_rejected(student, db):
    first, second = send(student, 'Meeting at four'), send(student, 'Lunch at noon')
    overwrite(db, second, stored(db, first))
    assert shown(student, second) == UNVERIFIED


def test_message_moved_to_another_channel_is_rejected(student, db):
    message_id = send(student, 'Meeting at four')
    course = db.execute('SELECT channel_id FROM "Courses" WHERE code = %s', ('CSC499',)).fetchone()[0]
    db.execute('UPDATE "Messages" SET channel_id = %s WHERE id = %s', (course, message_id))
    messages = student.get('/messages', params={'channel_id': course}).json()
    assert [m['text'] for m in messages if m['id'] == message_id] == [UNVERIFIED]


@pytest.mark.parametrize('value', ['planted text', 'enc:v1:AAAA', 'enc:v2:', 'enc:v2:not base64', 'enc:v2:AAAA'])
def test_missing_prefix_or_damaged_value_is_rejected(student, db, value):
    message_id = send(student, 'Meeting at four')
    overwrite(db, message_id, value)
    assert shown(student, message_id) == UNVERIFIED


def test_migration_moves_old_rows_and_can_run_twice(clean_messages, student, db, monkeypatch, capsys):
    import migrate_encryption

    monkeypatch.setenv('OLD_V1_KEY', OLD_TEXT_KEY)
    current, plain, version_one = send(student, 'current row'), send(student, 'x'), send(student, 'x')
    overwrite(db, plain, 'plaintext row')
    overwrite(db, version_one, old_format('version one row'))

    before = stored(db, plain)
    migrate_encryption.main(apply=False)
    assert '2 rows would change' in capsys.readouterr().out
    assert stored(db, plain) == before

    migrate_encryption.main(apply=True)
    assert '2 rows changed' in capsys.readouterr().out
    assert shown(student, current) == 'current row'
    assert shown(student, plain) == 'plaintext row'
    assert shown(student, version_one) == 'version one row'

    migrate_encryption.main(apply=True)
    assert '0 rows changed' in capsys.readouterr().out


def test_migration_changes_nothing_if_one_row_is_unreadable(clean_messages, student, db, monkeypatch):
    import migrate_encryption

    monkeypatch.setenv('OLD_V1_KEY', 'wrong key')
    plain, version_one = send(student, 'x'), send(student, 'x')
    overwrite(db, plain, 'plaintext row')
    overwrite(db, version_one, old_format('version one row'))
    with pytest.raises(SystemExit):
        migrate_encryption.main(apply=True)
    assert stored(db, plain) == 'plaintext row'


def test_key_rotation_keeps_messages_readable(clean_messages, student, monkeypatch):
    import migrate_encryption

    message_id = send(student, 'written under the old key')
    monkeypatch.setenv('PREVIOUS_ENCRYPTION_KEY', os.environ['MESSAGE_ENCRYPTION_KEY'])
    monkeypatch.setenv('MESSAGE_ENCRYPTION_KEY', base64.b64encode(secrets.token_bytes(32)).decode())
    assert shown(student, message_id) == UNVERIFIED
    migrate_encryption.main(apply=True)
    assert shown(student, message_id) == 'written under the old key'
