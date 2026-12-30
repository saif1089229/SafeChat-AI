import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import PASSWORD

STUDENT = '1089229@students.adu.ac.ae'
ADMIN = 'saif.admin@students.adu.ac.ae'


def code_at(secret, offset=0):
    import security

    return security._totp_at(secret, int(time.time()) // 30 + offset)


def login(client, email, code=None):
    return client.post('/login', json={'email': email, 'password': PASSWORD, 'totp_code': code})


@pytest.fixture(autouse=True)
def stay_in_one_time_step():
    """Avoid a test that starts at the end of a 30-second step."""
    if time.time() % 30 > 24:
        time.sleep(31 - time.time() % 30)


@pytest.fixture
def secret(student):
    secret = student.post('/2fa/setup').json()['secret']
    assert student.post('/2fa/enable', json={'code': code_at(secret, -1)}).status_code == 200
    return secret


def enable(client):
    secret = client.post('/2fa/setup').json()['secret']
    assert client.post('/2fa/enable', json={'code': code_at(secret, -1)}).status_code == 200
    return secret


def test_code_used_to_enable_cannot_be_used_to_sign_in(secret, new_client):
    assert login(new_client(), STUDENT, code_at(secret, -1)).status_code == 401


def test_code_works_once(secret, new_client):
    code = code_at(secret)
    assert login(new_client(), STUDENT, code).status_code == 200
    assert login(new_client(), STUDENT, code).status_code == 401


def test_older_code_is_refused_after_a_newer_one(secret, new_client):
    assert login(new_client(), STUDENT, code_at(secret, 1)).status_code == 200
    assert login(new_client(), STUDENT, code_at(secret)).status_code == 401


def test_same_code_sent_at_the_same_time_works_once(secret, new_client):
    code = code_at(secret)
    clients = [new_client() for _ in range(6)]
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda client: login(client, STUDENT, code).status_code, clients))
    assert sorted(results) == [200] + [401] * 5


def test_admin_is_locked_out_until_2fa_is_on(admin):
    for path in ('/admin/policies', '/channels', '/users'):
        assert admin.get(path).status_code == 403
    enable(admin)
    assert admin.get('/admin/policies').status_code == 200


def test_enabling_2fa_ends_other_sessions(admin, new_client):
    other = new_client()
    assert login(other, ADMIN).status_code == 200
    enable(admin)
    assert other.get('/me').status_code == 401


def test_admin_cannot_turn_2fa_off(admin):
    secret = enable(admin)
    assert admin.post('/2fa/disable', json={'password': PASSWORD, 'code': code_at(secret)}).status_code == 403


def test_student_can_turn_2fa_off(student, secret):
    assert student.post('/2fa/disable', json={'password': PASSWORD, 'code': code_at(secret)}).status_code == 200


def test_server_reset_lets_an_admin_enrol_again(admin, new_client):
    import reset_admin_2fa

    enable(admin)
    reset_admin_2fa.main(ADMIN)
    assert admin.get('/me').status_code == 401
    client = new_client()
    assert login(client, ADMIN).status_code == 200
    assert client.get('/admin/policies').status_code == 403
    enable(client)
    assert client.get('/admin/audit/verify').json()['valid'] is True


def test_reset_refuses_a_student_account():
    import reset_admin_2fa

    with pytest.raises(SystemExit):
        reset_admin_2fa.main(STUDENT)
