"""Move stored messages and 2FA secrets to enc:v2 under the current key.

Handles three cases: plaintext rows, enc:v1 rows, and enc:v2 rows under a previous key.
Without --apply it only counts rows. It is safe to run again.
"""

import base64
import hashlib
import os
import sys
from collections import Counter

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import text

from accounts import message_context, totp_context
from database import engine
from security import ENC_PREFIX, DecryptionError, check_encryption_key, decrypt_text, encrypt_text, parse_key

V1_PREFIX = 'enc:v1:'


def read_v1(stored):
    old_key = os.getenv('OLD_V1_KEY', '')
    if not old_key:
        raise DecryptionError('OLD_V1_KEY is not set.')
    try:
        blob = base64.b64decode(stored[len(V1_PREFIX):], validate=True)
        key = hashlib.sha256(old_key.encode()).digest()
        return AESGCM(key).decrypt(blob[:12], blob[12:], None).decode('utf-8')
    except (ValueError, InvalidTag):
        raise DecryptionError('Wrong OLD_V1_KEY or damaged value.') from None


def convert(stored, context):
    """Return (kind, new value). The new value is None when nothing has to change."""
    if not stored:
        return 'empty', None
    if stored.startswith(ENC_PREFIX):
        try:
            decrypt_text(stored, context)
            return 'already current', None
        except DecryptionError:
            previous = os.getenv('PREVIOUS_ENCRYPTION_KEY', '')
            if not previous:
                raise
            plain = decrypt_text(stored, context, parse_key(previous))
            return 'previous key', encrypt_text(plain, context)
    if stored.startswith(V1_PREFIX):
        return 'enc:v1', encrypt_text(read_v1(stored), context)
    if stored.startswith('enc:'):
        raise DecryptionError('Unknown encryption version.')
    return 'plaintext', encrypt_text(stored, context)


def main(apply):
    check_encryption_key()
    with engine.begin() as conn:
        if apply:
            conn.execute(text('LOCK TABLE "Messages", "Users" IN SHARE ROW EXCLUSIVE MODE'))
        rows = [('Messages', 'text', row.id, row.text, message_context(row.id, row.channel_id))
                for row in conn.execute(text('SELECT id, channel_id, text FROM "Messages" ORDER BY id'))]
        rows += [('Users', 'totp_secret', row.id, row.totp_secret, totp_context(row.id))
                 for row in conn.execute(text('SELECT id, totp_secret FROM "Users" ORDER BY id'))]
        counts, changes, unreadable = Counter(), [], []
        for table, column, row_id, stored, context in rows:
            try:
                kind, value = convert(stored, context)
            except DecryptionError as error:
                unreadable.append(f'{table} {row_id}: {error}')
                continue
            counts[table, kind] += 1
            if value is not None:
                changes.append((table, column, row_id, value))
        for (table, kind), count in sorted(counts.items()):
            print(f'{table}: {count} {kind}')
        if unreadable:
            print('\n'.join(unreadable))
            raise SystemExit(f'{len(unreadable)} unreadable rows. Nothing was changed.')
        if not apply:
            print(f'{len(changes)} rows would change. Run again with --apply after a backup.')
            return
        for table, column, row_id, value in changes:
            conn.execute(text(f'UPDATE "{table}" SET {column} = :value WHERE id = :id'), {'value': value, 'id': row_id})
        print(f'{len(changes)} rows changed.')


if __name__ == '__main__':
    main('--apply' in sys.argv[1:])
