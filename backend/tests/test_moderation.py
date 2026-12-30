"""The external services are replaced with fixed replies here. A live test needs real API keys."""

import httpx
import pytest

PNG = b'\x89PNG\r\n\x1a\n' + bytes(32)


class Services:
    """Stands in for httpx.post and records what the app sent."""

    def __init__(self):
        self.scores, self.unsafe, self.rewrite, self.down, self.calls = {}, False, 'Please check it again.', set(), []

    def __call__(self, url, **kwargs):
        name = 'moderation' if 'moderations' in url else 'links' if 'safebrowsing' in url else 'rewrite'
        self.calls.append((name, kwargs))
        if name in self.down:
            raise httpx.ConnectError('service down')
        reply = {
            'moderation': {'results': [{'category_scores': self.scores}]},
            'links': {'matches': [{}]} if self.unsafe else {},
            'rewrite': {'choices': [{'message': {'content': self.rewrite}}]},
        }[name]
        return httpx.Response(200, json=reply, request=httpx.Request('POST', url))


@pytest.fixture
def services(monkeypatch):
    import moderation

    fake = Services()
    monkeypatch.setattr(moderation.httpx, 'post', fake)
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    monkeypatch.setenv('SAFE_BROWSING_API_KEY', 'test')
    return fake


def send(client, text, confirm=False):
    return client.post('/messages', json={'channel_id': 1, 'text': text, 'confirm': confirm})


def send_image(client, confirm=False):
    return client.post('/messages/image', data={'channel_id': 1, 'confirm': str(confirm).lower()},
                       files={'image': ('photo.png', PNG, 'image/png')})


def last_event(db):
    return db.execute('SELECT decision, content_type, category, message_id FROM "ModerationEvents" ORDER BY id DESC LIMIT 1').fetchone()


@pytest.fixture(autouse=True)
def uploads(monkeypatch, tmp_path):
    import main

    monkeypatch.setattr(main, 'UPLOAD_DIR', tmp_path)


def test_openai_score_can_block_text(student, services, db):
    services.scores = {'hate': 0.95}
    assert send(student, 'See you at the library').status_code == 422
    assert last_event(db) == ('block', 'text', 'hate', None)


def test_openai_score_can_warn_and_the_sender_can_confirm(student, services):
    services.scores = {'harassment': 0.5}
    assert send(student, 'See you at the library').status_code == 409
    assert send(student, 'See you at the library', confirm=True).status_code == 201


def test_openai_score_can_block_an_image(student, services):
    services.scores = {'violence/graphic': 0.9}
    assert send_image(student).status_code == 422


def test_unsafe_link_is_blocked(student, services, db):
    services.unsafe = True
    assert send(student, 'Look at http://bad.example/page', confirm=True).status_code == 422
    assert last_event(db)[:3] == ('block', 'link', 'unsafe link')


def test_safe_link_is_sent(student, services):
    assert send(student, 'Look at https://react.dev/learn').status_code == 201
    links = [kwargs['json']['threatInfo']['threatEntries'] for name, kwargs in services.calls if name == 'links']
    assert links == [[{'url': 'https://react.dev/learn'}]]


def test_unchecked_link_needs_confirmation_and_is_logged(student, services, db):
    services.down = {'links'}
    reply = send(student, 'Look at https://react.dev/learn')
    assert reply.status_code == 409 and 'could not be checked' in reply.json()['detail']
    sent = send(student, 'Look at https://react.dev/learn', confirm=True)
    assert sent.status_code == 201
    assert last_event(db) == ('unchecked', 'link', None, sent.json()['id'])


def test_unchecked_image_needs_confirmation_and_is_logged(student, services, db):
    services.down = {'moderation'}
    assert send_image(student).status_code == 409
    sent = send_image(student, confirm=True)
    assert sent.status_code == 201
    assert last_event(db) == ('unchecked', 'image', None, sent.json()['id'])


def test_plain_text_still_works_when_every_service_is_down(student, services):
    services.down = {'moderation', 'links', 'rewrite'}
    assert send(student, 'See you at the library').status_code == 201


def test_rewrite_returns_the_polite_version(student, services):
    reply = student.post('/rewrite', json={'text': 'you are an idiot, check it again'})
    assert reply.json() == {'text': 'Please check it again.'}


def test_rewrite_is_unavailable_without_the_service(student, services):
    services.down = {'rewrite'}
    assert student.post('/rewrite', json={'text': 'you are an idiot'}).status_code == 503


def test_password_is_redacted_offline_and_the_result_can_be_sent(student, services):
    services.down = {'moderation', 'rewrite'}
    assert send(student, 'My portal password is Secret99!').status_code == 409
    text = student.post('/rewrite', json={'text': 'My portal password is Secret99!'}).json()['text']
    assert text == 'My portal password is [REDACTED]'
    assert send(student, text).status_code == 201


@pytest.mark.parametrize('text, score', [
    ('مرحبا يا شباب', 0.0),
    ('عندي كلب في البيت', 0.0),
    ('حديقة الحيوان جميلة', 0.0),
    ('هذا المشروع فاشل بسبب الخادم', 0.0),
    ('يا كلب', 0.65),
    ('انت حمار', 0.65),
    ('انت غبي جدا', 0.65),
    ('ساقتلك اليوم', 0.95),
])
def test_arabic_word_list(text, score):
    import moderation

    assert moderation.arabic_offensive_score(text) == score


def test_nothing_is_sent_to_a_service_without_a_key(monkeypatch):
    import moderation

    sent = []
    monkeypatch.setattr(moderation.httpx, 'post', lambda *args, **kwargs: sent.append(args))
    for name in ('OPENAI_API_KEY', 'SAFE_BROWSING_API_KEY'):
        monkeypatch.setenv(name, '')
    decision, category, _ = moderation.check_text('See https://example.com', [])
    assert decision == 'unchecked' and sent == []
