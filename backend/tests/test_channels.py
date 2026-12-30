def test_channel_list_shows_the_latest_message_of_each_channel(student):
    student.post('/messages', json={'channel_id': 1, 'text': 'First message'})
    latest = student.post('/messages', json={'channel_id': 1, 'text': 'Latest message'}).json()
    general = next(channel for channel in student.get('/channels').json() if channel['id'] == 1)
    assert general['last_message'] == 'Latest message'
    assert general['last_message_id'] == latest['id']
