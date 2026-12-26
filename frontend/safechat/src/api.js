const DEFAULT_API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8014';
const STORAGE_KEY = 'safechat_api_url';

export function getApiUrl() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved) return saved.replace(/\/+$/, '');
  } catch {
    // Storage can be blocked. Then use the default address.
  }
  return DEFAULT_API_URL.replace(/\/+$/, '');
}

export function setApiUrl(url) {
  const cleaned = (url || '').trim().replace(/\/+$/, '');
  try {
    if (!cleaned || cleaned === DEFAULT_API_URL.replace(/\/+$/, '')) {
      localStorage.removeItem(STORAGE_KEY);
    } else {
      localStorage.setItem(STORAGE_KEY, cleaned);
    }
  } catch {
    // Storage can be blocked. Then the address is not saved.
  }
  return getApiUrl();
}

export function apiUrl(path) {
  return `${getApiUrl()}${path}`;
}

/** True in the Android app, false in a browser. */
export function isPhoneApp() {
  return Boolean(window.Capacitor?.isNativePlatform?.());
}

// These answer 401 for a wrong password or code, not for an ended session.
const OWN_401 = ['/me', '/login', '/me/password', '/2fa/disable'];

export async function api(path, options = {}) {
  // The browser sets the Content-Type for file uploads itself.
  const isUpload = options.body instanceof FormData;
  let response;
  try {
    response = await fetch(apiUrl(path), {
      ...options,
      credentials: 'include',
      headers: isUpload ? options.headers : { 'Content-Type': 'application/json', ...options.headers },
    });
  } catch {
    throw new Error('Cannot reach the SafeChat server. Check your connection and try again.');
  }
  if (!response.ok) {
    if (response.status === 401 && !OWN_401.includes(path)) {
      window.dispatchEvent(new Event('safechat-session-ended'));
    }
    const body = await response.json().catch(() => ({}));
    let message = 'Request failed. Please try again.';
    if (typeof body.detail === 'string') {
      message = body.detail;
    } else if (Array.isArray(body.detail) && typeof body.detail[0]?.msg === 'string') {
      message = body.detail[0].msg.replace(/^Value error,\s*/i, '');
    }
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}
