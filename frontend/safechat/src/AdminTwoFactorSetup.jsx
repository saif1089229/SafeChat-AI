import { useState } from 'react';
import { api } from './api';

export default function AdminTwoFactorSetup({ onEnabled, onLogout }) {
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function run(action) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const start = () => run(async () => setSetup(await api('/2fa/setup', { method: 'POST' })));

  const enable = (event) => {
    event.preventDefault();
    run(async () => onEnabled(await api('/2fa/enable', { method: 'POST', body: JSON.stringify({ code }) })));
  };

  return (
    <main className="login-page">
      <form onSubmit={enable}>
        <div className="uae-accent-line" aria-hidden="true" />
        <h2>Set up two-factor authentication</h2>
        <p className="field-hint">Admin accounts need an authenticator app before they can continue.</p>
        {setup ? (
          <>
            {setup.qr_svg && (
              <div className="qr-box">
                <img src={`data:image/svg+xml;utf8,${encodeURIComponent(setup.qr_svg)}`} alt="2FA QR code" />
              </div>
            )}
            <code className="secret-code">{setup.secret}</code>
            <label>Enter 6-digit code
              <input
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={12}
                value={code}
                onChange={(event) => setCode(event.target.value)}
                required
              />
            </label>
            <button type="submit" className="primary-btn full-btn" disabled={busy || !code.trim()}>Enable 2FA</button>
          </>
        ) : (
          <button type="button" className="primary-btn full-btn" disabled={busy} onClick={start}>Show QR code</button>
        )}
        {error && <p className="panel-error" role="alert">{error}</p>}
        <button type="button" className="link-btn" onClick={onLogout}>Sign out</button>
      </form>
    </main>
  );
}
