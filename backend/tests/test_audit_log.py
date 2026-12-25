import psycopg
import pytest


@pytest.mark.parametrize('statement', [
    'UPDATE "AuditLog" SET details = \'changed\'',
    'DELETE FROM "AuditLog"',
    'TRUNCATE "AuditLog"',
])
def test_audit_log_is_append_only(db, statement):
    db.execute("""INSERT INTO "AuditLog" (admin_id, action, details)
                  SELECT id, 'test', 'test' FROM "Users" WHERE role = 'admin' LIMIT 1""")
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute(statement)


@pytest.mark.parametrize('table, columns', [('Blocks', 'blocker_id, blocked_id'), ('FriendRequests', 'sender_id, recipient_id')])
def test_a_user_cannot_block_or_befriend_themselves(db, table, columns):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(f'INSERT INTO "{table}" ({columns}) VALUES (1, 1)')


def test_friend_pair_is_unique_in_both_directions(db):
    db.execute('DELETE FROM "FriendRequests"')
    db.execute('INSERT INTO "FriendRequests" (sender_id, recipient_id) VALUES (1, 2)')
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute('INSERT INTO "FriendRequests" (sender_id, recipient_id) VALUES (2, 1)')
    db.execute('DELETE FROM "FriendRequests"')
