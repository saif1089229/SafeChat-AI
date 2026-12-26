import { useState } from 'react';
import { api, getApiUrl, setApiUrl } from './api';

export default function Login({ onLogin }) {
  const [mode, setMode] = useState('login');
  const [name, setName] = useState('');
  const [studentId, setStudentId] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [totpCode, setTotpCode] = useState('');
  const [needsTotp, setNeedsTotp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showServer, setShowServer] = useState(false);
  const [serverInput, setServerInput] = useState(getApiUrl());

  function switchMode(next) {
    setMode(next);
    setError('');
    setNotice('');
    setNeedsTotp(false);
    setTotpCode('');
    setPassword('');
    setConfirmPassword('');
  }

  function saveServer() {
    const active = setApiUrl(serverInput);
    setServerInput(active);
    setShowServer(false);
    setError('');
    setNotice(`Server set to ${active}`);
  }

  async function submit(event) {
    event.preventDefault();
    setError('');
    setNotice('');

    if (mode === 'register') {
      if (password !== confirmPassword) {
        setError('Passwords do not match.');
        return;
      }
      setBusy(true);
      try {
        const user = await api('/register', {
          method: 'POST',
          body: JSON.stringify({ name, student_id: studentId, email, password }),
        });
        setPassword('');
        setConfirmPassword('');
        if (user.account_status === 'approved') {
          onLogin(user);
        } else {
          setMode('login');
          setNotice('Account created. An admin must approve your student ID before you can sign in.');
        }
      } catch (err) {
        setError(err.message);
      } finally {
        setBusy(false);
      }
      return;
    }

    setBusy(true);
    try {
      const payload = needsTotp ? { email, password, totp_code: totpCode } : { email, password };
      const user = await api('/login', { method: 'POST', body: JSON.stringify(payload) });
      setPassword('');
      setTotpCode('');
      onLogin(user);
    } catch (err) {
      if (err.message === 'Two-factor authentication code required.') {
        setNeedsTotp(true);
      }
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-brand">
        <span className="security-pill">
          <span className="status-dot" aria-hidden="true" />
          Encrypted &amp; AI-Moderated
        </span>
        <h1>SafeChat AI</h1>
        <p className="login-subtitle">University communication with real-time safety checks.</p>
      </div>
      <form onSubmit={submit}>
        <div className="uae-accent-line" aria-hidden="true" />
        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={mode === 'login' ? 'auth-tab active' : 'auth-tab'}
            onClick={() => switchMode('login')}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'register'}
            className={mode === 'register' ? 'auth-tab active' : 'auth-tab'}
            onClick={() => switchMode('register')}
          >
            Register
          </button>
        </div>

        <h2>{mode === 'login' ? 'Sign in' : 'Create account'}</h2>

        {mode === 'register' && (
          <>
            <label>Full name
              <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={100} />
            </label>
            <label>Student ID (7 digits)
              <input
                inputMode="numeric"
                placeholder="e.g. 1089229"
                value={studentId}
                onChange={(event) => setStudentId(event.target.value)}
                required
                maxLength={12}
              />
            </label>
          </>
        )}

        <label>University email
          <input
            type="email"
            autoComplete="username"
            placeholder="1089229@students.adu.ac.ae"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </label>

        <label>Password
          <input
            type="password"
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>

        {mode === 'register' && (
          <>
            <p className="field-hint">
              Use at least 12 characters with uppercase, lowercase, a number, and a symbol.
            </p>
            <label>Confirm password
              <input
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                required
              />
            </label>
          </>
        )}

        {mode === 'login' && needsTotp && (
          <label>Authenticator code (6 digits)
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={12}
              value={totpCode}
              onChange={(event) => setTotpCode(event.target.value)}
              required
              autoFocus
            />
          </label>
        )}

        {notice && <p className="panel-notice" role="status">{notice}</p>}
        {error && <p className="panel-error" role="alert">{error}</p>}

        <button type="submit" className="primary-btn full-btn" disabled={busy}>
          {busy
            ? (mode === 'login' ? 'Signing in...' : 'Creating account...')
            : (mode === 'login' ? 'Sign in' : 'Create account')}
        </button>

        <div className="server-config">
          <button type="button" className="link-btn" onClick={() => setShowServer((open) => !open)}>
            {showServer ? 'Hide server settings' : 'Server settings'}
          </button>
          {showServer && (
            <div className="server-box">
              <label>Backend API URL
                <input
                  type="url"
                  value={serverInput}
                  onChange={(e) => setServerInput(e.target.value)}
                  placeholder="http://127.0.0.1:8014"
                />
              </label>
              <button type="button" onClick={saveServer}>Save URL</button>
            </div>
          )}
        </div>
      </form>
    </main>
  );
}
