import { useEffect, useState } from 'react';
import { api } from './api';

export default function ProfilesAndFriends({ me, onProfileChange, onMessage, onChannelsChange, onLogoutAll }) {
  const [name, setName] = useState(me.name);
  const [bio, setBio] = useState(me.bio);
  const [users, setUsers] = useState([]);
  const [friends, setFriends] = useState([]);
  const [requests, setRequests] = useState([]);
  const [courses, setCourses] = useState([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const [totpSetup, setTotpSetup] = useState(null);
  const [totpCode, setTotpCode] = useState('');
  const [disableOpen, setDisableOpen] = useState(false);
  const [disablePassword, setDisablePassword] = useState('');
  const [disableCode, setDisableCode] = useState('');

  const [pwOpen, setPwOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');

  async function refresh() {
    const [people, accepted, pending, courseList] = await Promise.all([
      api('/users'), api('/friends'), api('/friend-requests'), api('/courses'),
    ]);
    setUsers(people);
    setFriends(accepted);
    setRequests(pending);
    setCourses(courseList);
  }

  useEffect(() => {
    let active = true;
    Promise.all([api('/users'), api('/friends'), api('/friend-requests'), api('/courses')])
      .then(([people, accepted, pending, courseList]) => {
        if (active) {
          setUsers(people);
          setFriends(accepted);
          setRequests(pending);
          setCourses(courseList);
        }
      })
      .catch(() => { if (active) setError('Could not load profiles and friends. Try Refresh.'); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, []);

  async function run(action) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function saveProfile(event) {
    event.preventDefault();
    await run(async () => {
      const updated = await api('/me', {
        method: 'PATCH', body: JSON.stringify({ name, bio }),
      });
      onProfileChange(updated);
      setName(updated.name);
      setNotice('Profile saved.');
    });
  }

  async function changePassword(event) {
    event.preventDefault();
    if (newPassword !== confirmNewPassword) {
      setError('New passwords do not match.');
      return;
    }
    await run(async () => {
      await api('/me/password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
      setPwOpen(false);
      setNotice('Password updated. Other sessions have been signed out.');
    });
  }

  async function respond(path, method) {
    await run(async () => {
      await api(path, { method });
      await refresh();
    });
  }

  async function start2fa() {
    await run(async () => {
      const data = await api('/2fa/setup', { method: 'POST' });
      setTotpSetup(data);
      setTotpCode('');
    });
  }

  async function enable2fa(event) {
    event.preventDefault();
    await run(async () => {
      const updated = await api('/2fa/enable', {
        method: 'POST',
        body: JSON.stringify({ code: totpCode }),
      });
      onProfileChange(updated);
      setTotpSetup(null);
      setTotpCode('');
      setNotice('Two-factor authentication enabled.');
    });
  }

  async function toggleCourse(course) {
    await run(async () => {
      await api(`/courses/${course.id}/enroll`, { method: course.enrolled ? 'DELETE' : 'POST' });
      await refresh();
      if (onChannelsChange) onChannelsChange();
    });
  }

  async function disable2fa(event) {
    event.preventDefault();
    await run(async () => {
      const updated = await api('/2fa/disable', {
        method: 'POST',
        body: JSON.stringify({ password: disablePassword, code: disableCode }),
      });
      onProfileChange(updated);
      setDisableOpen(false);
      setDisablePassword('');
      setDisableCode('');
      setNotice('Two-factor authentication disabled.');
    });
  }

  const incoming = requests.filter((request) => request.recipient_id === me.id);
  const userName = (id) => users.find((user) => user.id === id)?.name || `User ${id}`;
  const qrDataUri = totpSetup?.qr_svg
    ? `data:image/svg+xml;utf8,${encodeURIComponent(totpSetup.qr_svg)}`
    : null;

  return (
    <aside className="profiles-panel" aria-label="Profiles and friends">
      <section className="panel-card">
        <h2>My profile</h2>
        <form onSubmit={saveProfile}>
          <p className="muted-meta">{me.email}{me.student_id ? ` · ID ${me.student_id}` : ''}</p>
          <label>Name
            <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={100} />
          </label>
          <label>Bio (optional)
            <textarea value={bio} onChange={(event) => setBio(event.target.value)} maxLength={300} rows={2} />
          </label>
          <button className="primary-btn" disabled={busy || !name.trim()}>Save profile</button>
        </form>
      </section>

      {notice && <p className="panel-notice" role="status">{notice}</p>}
      {error && <p className="panel-error" role="alert">{error}</p>}
      {busy && <p className="muted-meta" role="status">Loading...</p>}

      <section className="panel-card">
        <h2>Account security</h2>

        <div className="security-row">
          <span>Two-factor (2FA)</span>
          <span className={me.totp_enabled ? 'pill pill-ok' : 'pill'}>
            {me.totp_enabled ? 'Enabled' : 'Off'}
          </span>
        </div>

        {me.totp_enabled ? (
          me.role === 'admin' ? (
            <p className="muted-meta">Required for admin accounts.</p>
          ) : !disableOpen ? (
            <button type="button" disabled={busy} onClick={() => setDisableOpen(true)}>Disable 2FA</button>
          ) : (
            <form onSubmit={disable2fa} className="sub-form">
              <label>Current password
                <input type="password" value={disablePassword} onChange={(e) => setDisablePassword(e.target.value)} required />
              </label>
              <label>Authenticator code
                <input type="text" inputMode="numeric" value={disableCode} onChange={(e) => setDisableCode(e.target.value)} required maxLength={12} />
              </label>
              <div className="person-actions">
                <button className="primary-btn" disabled={busy}>Confirm disable</button>
                <button type="button" onClick={() => setDisableOpen(false)}>Cancel</button>
              </div>
            </form>
          )
        ) : totpSetup ? (
          <form onSubmit={enable2fa} className="sub-form">
            <p className="muted-meta">Scan with Google Authenticator or Authy, or enter the key manually:</p>
            {qrDataUri && (
              <div className="qr-box">
                <img src={qrDataUri} alt="2FA QR code" />
              </div>
            )}
            <code className="secret-code">{totpSetup.secret}</code>
            <label>Enter 6-digit code
              <input type="text" inputMode="numeric" value={totpCode} onChange={(e) => setTotpCode(e.target.value)} required maxLength={12} />
            </label>
            <div className="person-actions">
              <button className="primary-btn" disabled={busy || !totpCode.trim()}>Enable 2FA</button>
              <button type="button" onClick={() => setTotpSetup(null)}>Cancel</button>
            </div>
          </form>
        ) : (
          <button type="button" disabled={busy} onClick={start2fa}>Set up 2FA</button>
        )}

        <hr className="soft-rule" />

        {!pwOpen ? (
          <div className="person-actions">
            <button type="button" disabled={busy} onClick={() => setPwOpen(true)}>Change password</button>
            {onLogoutAll && (
              <button type="button" disabled={busy} onClick={onLogoutAll}>Sign out all devices</button>
            )}
          </div>
        ) : (
          <form onSubmit={changePassword} className="sub-form">
            <label>Current password
              <input type="password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required />
            </label>
            <label>New password (12+ chars)
              <input type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required />
            </label>
            <label>Confirm new password
              <input type="password" value={confirmNewPassword} onChange={(e) => setConfirmNewPassword(e.target.value)} required />
            </label>
            <div className="person-actions">
              <button className="primary-btn" disabled={busy}>Update password</button>
              <button type="button" onClick={() => setPwOpen(false)}>Cancel</button>
            </div>
          </form>
        )}
      </section>

      <section className="panel-card">
        <div className="section-head">
          <h2>My courses</h2>
        </div>
        {courses.length === 0 ? <p className="muted-meta">No courses available.</p> : (
          <ul className="clean-list">
            {courses.map((course) => (
              <li key={course.id} className="friend">
                <span><strong>{course.code}</strong> {course.title}</span>
                <button type="button" disabled={busy} onClick={() => toggleCourse(course)}>
                  {course.enrolled ? 'Leave' : 'Join chat'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel-card">
        <div className="section-head">
          <h2>Friends</h2>
          <button type="button" className="subtle-btn" disabled={busy} onClick={() => run(refresh)}>Refresh</button>
        </div>

        {incoming.length > 0 && (
          <div className="sub-group">
            <h3>Incoming requests</h3>
            {incoming.map((request) => (
              <div className="person" key={request.id}>
                <strong>{userName(request.sender_id)}</strong>
                <div className="person-actions">
                  <button className="primary-btn" disabled={busy} onClick={() => respond(`/friend-requests/${request.id}/accept`, 'POST')}>Accept</button>
                  <button disabled={busy} onClick={() => respond(`/friend-requests/${request.id}`, 'DELETE')}>Decline</button>
                </div>
              </div>
            ))}
          </div>
        )}

        {friends.length === 0 ? <p className="muted-meta">No friends yet.</p> : (
          <ul className="clean-list">
            {friends.map((friend) => (
              <li key={friend.id} className="friend">
                <span>{friend.name}</span>
                <button type="button" onClick={() => onMessage(friend.id)}>Message</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel-card">
        <h2>People</h2>
        {users.filter((user) => user.id !== me.id).map((user) => {
          const isFriend = friends.some((friend) => friend.id === user.id);
          const pending = requests.find((request) => request.sender_id === user.id || request.recipient_id === user.id);
          return (
            <div className="person" key={user.id}>
              <strong>{user.name}</strong>
              <p className="muted-meta">{user.email}</p>
              {user.bio && <p>{user.bio}</p>}
              {isFriend ? <span className="pill pill-ok">Friend</span> : pending ? (
                <span className="pill">{pending.sender_id === me.id ? 'Request sent' : 'Incoming request'}</span>
              ) : (
                <button disabled={busy} onClick={() => run(async () => {
                  await api('/friend-requests', { method: 'POST', body: JSON.stringify({ recipient_id: user.id }) });
                  await refresh();
                })}>Add friend</button>
              )}
            </div>
          );
        })}
      </section>
    </aside>
  );
}
