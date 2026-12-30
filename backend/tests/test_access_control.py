"""What a visitor, a student and a student outside a chat are allowed to do."""

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import PASSWORD


def register(client, **changes):
    data = {'name': 'New Student', 'student_id': '1090001', 'email': '1090001@students.adu.ac.ae', 'password': PASSWORD}
    return client.post('/register', json=data | changes)


@pytest.mark.parametrize('changes', [
    {'email': '1090001@gmail.com'},
    {'student_id': '1090002'},
    {'student_id': '109000', 'email': '109000@students.adu.ac.ae'},
    {'password': 'NoSymbol2026x'},
    {'role': 'admin'},
    {'account_status': 'approved'},
])
def test_registration_refuses_wrong_details_and_extra_fields(new_client, db, changes):
    assert register(new_client(), **changes).status_code == 422
    assert db.execute('SELECT count(*) FROM "Users" WHERE student_id LIKE \'10900%\'').fetchone()[0] == 0


def test_request_from_another_website_is_refused(student):
    reply = student.post('/messages', json={'channel_id': 1, 'text': 'Hello'}, headers={'Origin': 'https://other.example'})
    assert reply.status_code == 403


def test_session_cookie_is_protected_and_only_its_hash_is_stored(student, new_client, db):
    reply = new_client().post('/login', json={'email': '1089229@students.adu.ac.ae', 'password': PASSWORD})
    cookie = reply.headers['set-cookie']
    assert 'HttpOnly' in cookie and 'samesite=strict' in cookie.lower()
    token = reply.cookies['safechat_session']
    stored = [row[0] for row in db.execute('SELECT token_hash FROM "Sessions"')]
    assert token not in stored and hashlib.sha256(token.encode()).hexdigest() in stored


@pytest.mark.parametrize('method, path', [
    ('GET', '/admin/accounts'), ('GET', '/admin/reports'), ('GET', '/admin/audit'),
    ('PATCH', '/admin/policies/1'), ('PATCH', '/admin/accounts/2'), ('POST', '/admin/courses'),
])
def test_student_cannot_use_admin_routes(student, new_client, method, path):
    assert student.request(method, path, json={}).status_code == 403
    assert new_client().request(method, path, json={}).status_code == 401


def test_student_cannot_read_a_course_without_enrolment(student, db):
    course, channel = db.execute('SELECT id, channel_id FROM "Courses" WHERE code = \'CSC305\'').fetchone()
    student.delete(f'/courses/{course}/enroll')
    assert student.get('/messages', params={'channel_id': channel}).status_code == 403
    assert student.post(f'/courses/{course}/enroll').status_code == 201
    assert student.get('/messages', params={'channel_id': channel}).status_code == 200
    assert student.delete(f'/courses/{course}/enroll').status_code == 204


def test_student_cannot_read_or_change_what_belongs_to_others(student, classmate, outsider, friends):
    chat = student.post('/direct-messages', json={'user_id': friends}).json()['id']
    message = student.post('/messages', json={'channel_id': chat, 'text': 'See you at 4'}).json()['id']
    assert classmate.get('/messages', params={'channel_id': chat}).status_code == 200
    assert outsider.get('/messages', params={'channel_id': chat}).status_code == 404
    assert outsider.post('/direct-messages', json={'user_id': friends}).status_code == 403
    assert classmate.patch(f'/messages/{message}', json={'text': 'Changed'}).status_code == 403
    assert classmate.delete(f'/messages/{message}').status_code == 403


def test_sql_in_a_message_or_filter_is_treated_as_text(student, admin_2fa, db):
    text = "Homework: '); DROP TABLE \"Messages\"; --"
    assert student.post('/messages', json={'channel_id': 1, 'text': text, 'confirm': True}).json()['text'] == text
    assert db.execute('SELECT count(*) FROM "Messages"').fetchone()[0] > 0
    assert admin_2fa.get('/admin/events', params={'category': "' OR '1'='1"}).json() == []


def test_sign_in_and_registration_are_limited(new_client):
    client = new_client()
    replies = [register(client, email=f'109100{i}@students.adu.ac.ae', student_id=f'109100{i}', password=PASSWORD).status_code
               for i in range(6)]
    assert replies == [201] * 5 + [429]
    wrong = {'email': '1089229@students.adu.ac.ae', 'password': 'Wrong!Password1'}
    assert [client.post('/login', json=wrong).status_code for _ in range(11)] == [401] * 10 + [429]


def test_values_that_postgresql_cannot_store_are_refused(student, new_client):
    assert student.patch('/me', json={'name': 'Saif\0'}).status_code == 422
    assert new_client().post('/login', json={'email': 'a\0@students.adu.ac.ae', 'password': PASSWORD}).status_code in (401, 422)
    assert student.get('/messages', params={'channel_id': 99999999999999}).status_code == 422
    assert student.post('/messages', json={'channel_id': 10 ** 20, 'text': 'Hello'}).status_code == 422
    assert student.get('/me').json()['name'] == 'Saif Khaled Alshehhi'


def test_enrolling_twice_at_the_same_time_works(student, db):
    course = db.execute('SELECT id FROM "Courses" WHERE code = \'CSC305\'').fetchone()[0]
    for _ in range(5):
        student.delete(f'/courses/{course}/enroll')
        with ThreadPoolExecutor(6) as pool:
            replies = list(pool.map(lambda _: student.post(f'/courses/{course}/enroll').status_code, range(6)))
        assert replies == [201] * 6
    student.delete(f'/courses/{course}/enroll')
