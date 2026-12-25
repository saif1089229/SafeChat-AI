def test_database_default_is_pending(db):
    row = db.execute('INSERT INTO "Users" (name) VALUES (%s) RETURNING account_status', ('No status given',)).fetchone()
    assert row[0] == 'pending'


def test_model_default_is_pending():
    import accounts

    assert accounts.User(name='No status given').account_status == 'pending'


def test_new_student_cannot_sign_in_before_approval(new_client, db):
    client = new_client()
    account = {'email': '1099001@students.adu.ac.ae', 'password': 'Test!Password2026'}
    reply = client.post('/register', json={'name': 'New Student', 'student_id': '1099001', **account})
    assert reply.status_code == 201 and reply.json()['account_status'] == 'pending'
    assert client.post('/login', json=account).status_code == 403


def test_team_accounts_stay_approved(db):
    row = db.execute('SELECT count(*) FROM "Users" WHERE email IS NOT NULL AND account_status = %s AND id < 100 '
                     "AND email NOT LIKE '10990%%'", ('approved',)).fetchone()
    assert row[0] == 6
