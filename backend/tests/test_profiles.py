def sign_in(client, db, user_id):
    import accounts
    from conftest import PASSWORD

    db.execute('UPDATE "Users" SET password_hash = %s WHERE id = %s', (accounts.hash_password(PASSWORD), user_id))
    email = db.execute('SELECT email FROM "Users" WHERE id = %s', (user_id,)).fetchone()[0]
    assert client.post('/login', json={'email': email, 'password': PASSWORD}).status_code == 200
    return client


def test_profile_can_be_updated(student):
    before = student.get('/me').json()
    assert student.patch('/me', json={'name': 'New Name', 'bio': 'Third year'}).json()['bio'] == 'Third year'
    assert student.get('/me').json()['name'] == 'New Name'
    assert student.patch('/me', json={'name': '   ', 'bio': ''}).status_code == 422
    student.patch('/me', json={'name': before['name'], 'bio': before['bio']})


def test_directory_lists_only_approved_accounts(student, db):
    db.execute("""INSERT INTO "Users" (name, email) VALUES ('Waiting', '1099002@students.adu.ac.ae') ON CONFLICT DO NOTHING""")
    names = [user['name'] for user in student.get('/users').json()]
    assert 'Waiting' not in names and len(names) >= 6


def test_friend_request_can_be_declined_then_accepted(student, new_client, db):
    db.execute('DELETE FROM "FriendRequests"')
    other = sign_in(new_client(), db, 2)
    first = student.post('/friend-requests', json={'recipient_id': 2}).json()['id']
    assert student.post(f'/friend-requests/{first}/accept').status_code == 403
    assert other.delete(f'/friend-requests/{first}').status_code == 204
    assert student.get('/friends').json() == []

    second = student.post('/friend-requests', json={'recipient_id': 2}).json()['id']
    assert other.post(f'/friend-requests/{second}/accept').json()['status'] == 'accepted'
    assert [friend['id'] for friend in student.get('/friends').json()] == [2]


def test_user_cannot_send_a_request_to_themselves(student):
    assert student.post('/friend-requests', json={'recipient_id': 1}).status_code == 400


def test_wrong_length_names_the_field(new_client):
    """The answer must say what is wrong, not only 'String should have at least 7 characters'."""
    client = new_client()
    data = {'name': 'Test', 'student_id': '90001', 'email': '9000001@students.adu.ac.ae', 'password': 'Strong!Pass2026'}
    short_id = client.post('/register', json=data)
    short_password = client.post('/register', json={**data, 'student_id': '9000001', 'password': 'Aa1!'})
    assert short_id.status_code == short_password.status_code == 422
    assert 'Student ID must be a 7-digit' in short_id.json()['detail'][0]['msg']
    assert 'Password must be at least 12' in short_password.json()['detail'][0]['msg']
