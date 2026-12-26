import { useEffect, useRef, useState } from 'react';
import './App.css';
import AdminDashboard from './AdminDashboard';
import AdminTwoFactorSetup from './AdminTwoFactorSetup';
import { api, apiUrl, isPhoneApp } from './api';
import Login from './Login';
import ProfilesAndFriends from './ProfilesAndFriends';

const ALLOWED_IMAGES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp']);
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const NO_CONNECTION = 'No connection to SafeChat. Trying again...';
const URL_SPLIT = /(https?:\/\/[^\s]+)/g;

function initials(name) {
  return (name || '?').trim().split(/\s+/).slice(0, 2).map((p) => p[0]).join('').toUpperCase();
}

function formatDayLabel(iso) {
  const date = new Date(iso);
  const now = new Date();
  const startOf = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diffDays = Math.round((startOf(now) - startOf(date)) / 86400000);
  if (diffDays === 0) return 'Today';
  if (diffDays === 1) return 'Yesterday';
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function formatShortTime(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function formatFileSize(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function renderMessageText(text) {
  const parts = text.split(URL_SPLIT);
  return parts.map((part, idx) => (
    /^https?:\/\//.test(part)
      ? <a key={idx} className="msg-link" href={part} target="_blank" rel="noopener noreferrer">{part}</a>
      : <span key={idx}>{part}</span>
  ));
}

function ChatImage({ url, sender }) {
  // In the Android app, a plain image tag does not send the session cookie.
  const [src, setSrc] = useState(isPhoneApp() ? '' : url);

  useEffect(() => {
    if (!isPhoneApp()) return undefined;
    let active = true;
    let objectUrl = '';
    fetch(url)
      .then((response) => (response.ok ? response.blob() : Promise.reject(new Error('Image not available'))))
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => {});
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  if (!src) return <p className="muted-meta">Loading image...</p>;
  const picture = <img className="message-image" src={src} alt={`Image from ${sender}`} />;
  if (isPhoneApp()) return picture;
  return <a href={src} target="_blank" rel="noreferrer" title="Open full size">{picture}</a>;
}

function ChannelList({ channels, activeId, seenByChannel, onSelect }) {
  const [search, setSearch] = useState('');
  const term = search.trim().toLowerCase();
  const filtered = term
    ? channels.filter((channel) => (
      channel.name.toLowerCase().includes(term)
      || (channel.last_message || '').toLowerCase().includes(term)
    ))
    : channels;
  const groups = [
    ['Channels', filtered.filter((channel) => !channel.direct_user_id && !channel.course_code)],
    ['Course chats', filtered.filter((channel) => channel.course_code)],
    ['Direct messages', filtered.filter((channel) => channel.direct_user_id)],
  ];
  return (
    <aside className="channel-list" aria-label="Channel list">
      <input
        type="search"
        className="channel-search"
        aria-label="Search chats"
        placeholder="Search chats..."
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {groups.map(([title, list]) => list.length > 0 && (
        <div key={title}>
          <h2>{title}</h2>
          <ul>
            {list.map((channel) => {
              const seenId = seenByChannel[channel.id];
              const unread = channel.id !== activeId && channel.last_message_id && seenId !== undefined && channel.last_message_id > seenId;
              return (
                <li key={channel.id}>
                  <button
                    type="button"
                    className={channel.id === activeId ? 'channel active' : 'channel'}
                    onClick={() => onSelect(channel.id)}
                  >
                    <span className="avatar" aria-hidden="true">
                      {channel.direct_user_id ? initials(channel.name) : channel.course_code ? channel.course_code.slice(0, 3) : '#'}
                    </span>
                    <span className="channel-info">
                      <span className="channel-row">
                        <span className="channel-name">{channel.name}</span>
                        {channel.last_message_at && (
                          <span className="channel-time">{formatShortTime(channel.last_message_at)}</span>
                        )}
                      </span>
                      <span className="channel-row">
                        <span className="channel-preview">
                          {channel.last_message || (channel.member_count ? `${channel.member_count} enrolled` : 'No messages yet')}
                        </span>
                        {unread && <span className="unread-dot" aria-label="Unread messages" />}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {filtered.length === 0 && <p className="empty-list">No matching chats.</p>}
    </aside>
  );
}

function ReportForm({ onSend, onCancel }) {
  const [reason, setReason] = useState('');
  return (
    <form className="report-form" onSubmit={(e) => { e.preventDefault(); onSend(reason); }}>
      <input
        aria-label="Report reason"
        placeholder="Why are you reporting this message?"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        maxLength={300}
        autoFocus
      />
      <button type="submit" className="primary-btn" disabled={!reason.trim()}>Send report</button>
      <button type="button" onClick={onCancel}>Cancel</button>
    </form>
  );
}

function EditForm({ initialText, busy, onSave, onCancel }) {
  const [value, setValue] = useState(initialText);
  return (
    <form className="report-form" onSubmit={(e) => { e.preventDefault(); onSave(value); }}>
      <input
        dir="auto"
        aria-label="Edit message"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        autoFocus
      />
      <button type="submit" className="primary-btn" disabled={busy || !value.trim()}>Save</button>
      <button type="button" onClick={onCancel}>Cancel</button>
    </form>
  );
}

function MessagesArea({
  messages, loading, channelName, userName, meId, isAdmin, busy,
  reportingId, editingId, onReport, onSendReport, onCancelReport,
  onStartEdit, onSaveEdit, onCancelEdit, onDelete,
}) {
  const listRef = useRef(null);
  const nearBottomRef = useRef(true);
  const [scrolledUp, setScrolledUp] = useState(false);

  const handleScroll = () => {
    const el = listRef.current;
    if (!el) return;
    const near = (el.scrollHeight - el.scrollTop - el.clientHeight) < 90;
    nearBottomRef.current = near;
    setScrolledUp(!near);
  };

  useEffect(() => {
    const el = listRef.current;
    if (el && nearBottomRef.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages.length]);

  const jumpToBottom = () => {
    const el = listRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    nearBottomRef.current = true;
    setScrolledUp(false);
  };

  return (
    <section className="messages" aria-label="Messages" ref={listRef} onScroll={handleScroll}>
      {!loading && messages.length === 0 && (
        <div className="empty-chat">
          <p><strong>No messages in {channelName || 'this chat'} yet.</strong></p>
          <p className="muted-meta">Messages are checked for safety and encrypted at rest before storage.</p>
        </div>
      )}
      {messages.map((message, index) => {
        const day = formatDayLabel(message.created_at);
        const prevDay = index > 0 ? formatDayLabel(messages[index - 1].created_at) : '';
        const showDay = day !== prevDay;
        const sender = message.sender_name || userName(message.user_id);
        const imageUrl = !message.deleted_at && message.image_path && apiUrl(`/images/${message.image_path}`);
        const isMine = message.user_id === meId;
        const canEdit = isMine && !message.deleted_at && !message.image_path;
        const canDelete = (isMine || isAdmin) && !message.deleted_at;

        return (
          <div key={message.id} className="message-group">
            {showDay && <div className="day-divider"><span>{day}</span></div>}
            <article className={isMine ? 'message mine' : 'message'}>
              <div className="message-meta">
                <strong className="author">{sender}</strong>
                <time className="time" dateTime={message.created_at} title={new Date(message.created_at).toLocaleString()}>
                  {message.edited_at && !message.deleted_at ? '(edited) ' : ''}
                  {new Date(message.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </time>
              </div>
              {message.deleted_at ? (
                <p className="text deleted-text">This message was deleted.</p>
              ) : editingId === message.id ? (
                <EditForm
                  initialText={message.text}
                  busy={busy}
                  onSave={(text) => onSaveEdit(message.id, text)}
                  onCancel={onCancelEdit}
                />
              ) : (
                <>
                  {imageUrl && <ChatImage url={imageUrl} sender={sender} />}
                  {message.text && <p className="text" dir="auto">{renderMessageText(message.text)}</p>}
                </>
              )}
              {!message.deleted_at && editingId !== message.id && reportingId !== message.id && (
                <div className="msg-actions">
                  {canEdit && (
                    <button type="button" className="msg-action-btn" onClick={() => onStartEdit(message.id)}>Edit</button>
                  )}
                  {canDelete && (
                    <button type="button" className="msg-action-btn" onClick={() => onDelete(message.id)}>Delete</button>
                  )}
                  {!isMine && (
                    <button type="button" className="msg-action-btn" onClick={() => onReport(message.id)}>Report</button>
                  )}
                </div>
              )}
              {reportingId === message.id && (
                <ReportForm onSend={(reason) => onSendReport(message.id, reason)} onCancel={onCancelReport} />
              )}
            </article>
          </div>
        );
      })}
      {scrolledUp && messages.length > 0 && (
        <button type="button" className="jump-bottom" onClick={jumpToBottom}>
          Jump to latest
        </button>
      )}
    </section>
  );
}

function WarningArea({ warning, busy, onEdit, onRewrite, onChooseImage, onSendAnyway }) {
  if (!warning) return null;
  return (
    <div className="warning" aria-label="Warning area" role="alert">
      <span className="warning-label">Warning:</span>
      <span className="warning-text">{warning.text}</span>
      {warning.moderated && (
        <div className="warning-actions">
          {warning.image ? (
            <button type="button" onClick={onChooseImage}>Choose another image</button>
          ) : (
            <>
              <button type="button" onClick={onEdit}>Edit message</button>
              <button type="button" className="primary-btn" disabled={busy} onClick={onRewrite}>Safe Rewrite</button>
            </>
          )}
          {warning.canSend && (
            <button type="button" disabled={busy} onClick={onSendAnyway}>Send anyway</button>
          )}
        </div>
      )}
    </div>
  );
}

function MessageInput({ value, onChange, onSend, onImage, busy, inputRef }) {
  return (
    <form
      className="input-bar"
      onSubmit={(e) => {
        e.preventDefault();
        onSend();
      }}
    >
      <textarea
        ref={inputRef}
        dir="auto"
        className="message-input"
        placeholder="Type a message..."
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            onSend();
          }
        }}
        rows={1}
      />
      <button type="button" className="image-button" onClick={onImage}>
        Image
      </button>
      <button type="submit" className="send-button" disabled={busy || !value.trim()}>
        {busy ? 'Sending...' : 'Send'}
      </button>
    </form>
  );
}

function Chat({ me, onProfileChange, onLogout, onLogoutAll }) {
  const [channels, setChannels] = useState([]);
  const [seenByChannel, setSeenByChannel] = useState({});
  const [activeChannel, setActiveChannel] = useState(null);
  const [users, setUsers] = useState([]);
  const [blockedIds, setBlockedIds] = useState([]);
  const [draft, setDraft] = useState('');
  const [messages, setMessages] = useState([]);
  const [warning, setWarning] = useState(null);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [image, setImage] = useState(null);
  const [showAdmin, setShowAdmin] = useState(false);
  const [showPanel, setShowPanel] = useState(true);
  const [mobileView, setMobileView] = useState('chats');
  const [reportingId, setReportingId] = useState(null);
  const [editingId, setEditingId] = useState(null);
  const inputRef = useRef(null);
  const fileInputRef = useRef(null);

  const refreshChannels = () => {
    api('/channels').then((savedChannels) => {
      setChannels(savedChannels);
      // The open chat is gone after leaving its course. Then show the first chat.
      setActiveChannel((id) => (savedChannels.some((ch) => ch.id === id) ? id : savedChannels[0]?.id ?? null));
      setSeenByChannel((prev) => {
        const next = { ...prev };
        for (const ch of savedChannels) {
          if (next[ch.id] === undefined) next[ch.id] = ch.last_message_id || 0;
        }
        return next;
      });
    }).catch(() => {});
  };

  useEffect(() => {
    let active = true;
    Promise.all([api('/channels'), api('/users'), api('/blocks')])
      .then(([savedChannels, people, blocked]) => {
        if (!active) return;
        setChannels(savedChannels);
        const initialSeen = {};
        for (const ch of savedChannels) initialSeen[ch.id] = ch.last_message_id || 0;
        setSeenByChannel(initialSeen);
        setUsers(people);
        setBlockedIds(blocked.map((user) => user.id));
        setActiveChannel(savedChannels[0]?.id ?? null);
      })
      .catch(() => {
        if (active) {
          setError('Could not load channels. Check that the backend is running.');
          setLoading(false);
        }
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (activeChannel === null) return;
    const controller = new AbortController();

    async function loadMessages() {
      try {
        const savedMessages = await api(`/messages?channel_id=${activeChannel}`, {
          signal: controller.signal,
        });
        setMessages(savedMessages);
        const lastId = savedMessages.length ? savedMessages[savedMessages.length - 1].id : 0;
        setSeenByChannel((prev) => ({ ...prev, [activeChannel]: Math.max(prev[activeChannel] || 0, lastId) }));
        setError((text) => (text === NO_CONNECTION ? '' : text));
      } catch (err) {
        if (!controller.signal.aborted) setError(err.status ? err.message : NO_CONNECTION);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }

    loadMessages();
    const timer = setInterval(loadMessages, 3000);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [activeChannel]);

  useEffect(() => {
    const timer = setInterval(() => {
      api('/channels').then((savedChannels) => {
        setChannels(savedChannels);
        setSeenByChannel((prev) => {
          const next = { ...prev };
          for (const ch of savedChannels) {
            if (next[ch.id] === undefined) next[ch.id] = ch.last_message_id || 0;
          }
          return next;
        });
      }).catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, []);

  // Back button of the phone. MainActivity.java calls this.
  useEffect(() => {
    window.safechatBack = () => {
      if (!showAdmin && mobileView === 'chats') return false;
      setShowAdmin(false);
      setMobileView('chats');
      return true;
    };
    return () => { delete window.safechatBack; };
  }, [showAdmin, mobileView]);

  const selectChannel = (id) => {
    setMobileView('chat');
    const chosen = channels.find((c) => c.id === id);
    if (chosen?.last_message_id) {
      setSeenByChannel((prev) => ({ ...prev, [id]: chosen.last_message_id }));
    }
    if (id === activeChannel) return;
    setActiveChannel(id);
    setMessages([]);
    setLoading(true);
    setWarning(null);
    setError('');
    setNotice('');
    setReportingId(null);
    setEditingId(null);
  };

  const openDirectChat = async (userId) => {
    setError('');
    try {
      const channel = await api('/direct-messages', {
        method: 'POST',
        body: JSON.stringify({ user_id: userId }),
      });
      setChannels((list) => list.some((c) => c.id === channel.id) ? list : [...list, channel]);
      selectChannel(channel.id);
    } catch (err) {
      setError(err.message);
    }
  };

  const addMessage = (savedMessage) => {
    setMessages((current) => current.some((m) => m.id === savedMessage.id) ? current : [...current, savedMessage]);
    setSeenByChannel((prev) => ({ ...prev, [savedMessage.channel_id]: savedMessage.id }));
    refreshChannels();
  };

  const replaceMessage = (updated) => {
    setMessages((current) => current.map((m) => (m.id === updated.id ? updated : m)));
    refreshChannels();
  };

  const handleSend = async (confirm = false) => {
    const text = draft.trim();
    if (!text || sending) return;
    setSending(true);
    setError('');
    try {
      const savedMessage = await api('/messages', {
        method: 'POST',
        body: JSON.stringify({ channel_id: activeChannel, text, confirm }),
      });
      addMessage(savedMessage);
      setDraft((current) => current.trim() === text ? '' : current);
      setWarning(null);
    } catch (err) {
      if (err.status === 409 || err.status === 422) {
        setWarning({ text: err.message, moderated: true, canSend: err.status === 409 });
      } else if (err.status === 403 || err.status === 429) {
        setError(err.message);
      } else {
        setError('Could not send message. Your text has been kept so you can try again.');
      }
    } finally {
      setSending(false);
    }
  };

  const handleSaveEdit = async (messageId, newText, confirm = false) => {
    const text = newText.trim();
    if (!text || sending) return;
    setSending(true);
    setError('');
    try {
      const updated = await api(`/messages/${messageId}`, {
        method: 'PATCH',
        body: JSON.stringify({ text, confirm }),
      });
      replaceMessage(updated);
      setEditingId(null);
      setWarning(null);
    } catch (err) {
      if (err.status === 409 || err.status === 422) {
        setWarning({
          text: err.message,
          moderated: true,
          canSend: err.status === 409,
          editId: messageId,
          editText: text,
        });
      } else {
        setError(err.message);
      }
    } finally {
      setSending(false);
    }
  };

  const handleDeleteMessage = async (messageId) => {
    if (!window.confirm('Delete this message for everyone?')) return;
    setError('');
    setNotice('');
    try {
      const updated = await api(`/messages/${messageId}`, { method: 'DELETE' });
      replaceMessage(updated);
      if (editingId === messageId) setEditingId(null);
      if (reportingId === messageId) setReportingId(null);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleRewrite = async () => {
    const source = warning?.editText || draft.trim();
    if (!source) return;
    setSending(true);
    setError('');
    try {
      const suggestion = await api('/rewrite', {
        method: 'POST',
        body: JSON.stringify({ text: source }),
      });
      if (warning?.editId) {
        await handleSaveEdit(warning.editId, suggestion.text, false);
      } else {
        setDraft(suggestion.text);
        setWarning(null);
        inputRef.current?.focus();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  };

  const handleEdit = () => {
    setWarning(null);
    inputRef.current?.focus();
  };

  const handleDraftChange = (value) => {
    setDraft(value);
    if (warning?.moderated && !warning.editId) setWarning(null);
  };

  const chooseImage = () => fileInputRef.current?.click();

  const clearImage = () => {
    if (image) URL.revokeObjectURL(image.url);
    setImage(null);
  };

  const handleImageChosen = (event) => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    if (!ALLOWED_IMAGES.has(file.type)) {
      setError('Choose a PNG, JPEG, GIF, or WebP image.');
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setError('Images must be 5 MB or smaller.');
      return;
    }
    clearImage();
    setImage({ file, url: URL.createObjectURL(file) });
    setWarning(null);
    setError('');
  };

  const sendImage = async (confirm = false) => {
    if (!image || sending) return;
    setSending(true);
    setError('');
    const form = new FormData();
    form.append('channel_id', activeChannel);
    form.append('image', image.file);
    form.append('confirm', confirm);
    try {
      const savedMessage = await api('/messages/image', { method: 'POST', body: form });
      addMessage(savedMessage);
      clearImage();
      setWarning(null);
    } catch (err) {
      if (err.status === 409 || err.status === 422) {
        setWarning({ text: err.message, moderated: true, canSend: err.status === 409, image: true });
      } else {
        setError(err.status ? err.message : 'Could not send image. Please try again.');
      }
    } finally {
      setSending(false);
    }
  };

  const reportMessage = async (messageId, reason) => {
    setError('');
    setNotice('');
    try {
      await api('/reports', { method: 'POST', body: JSON.stringify({ message_id: messageId, reason }) });
      setReportingId(null);
      setNotice('Report sent. An admin will review it.');
    } catch (err) {
      setError(err.message);
    }
  };

  const current = channels.find((channel) => channel.id === activeChannel);
  const directUserId = current?.direct_user_id;
  const isBlocked = blockedIds.includes(directUserId);
  const userName = (id) => id === me.id ? me.name : users.find((user) => user.id === id)?.name || `User ${id}`;

  const toggleBlock = async () => {
    setError('');
    try {
      if (isBlocked) {
        await api(`/blocks/${directUserId}`, { method: 'DELETE' });
        setBlockedIds((ids) => ids.filter((id) => id !== directUserId));
      } else {
        await api('/blocks', { method: 'POST', body: JSON.stringify({ user_id: directUserId }) });
        setBlockedIds((ids) => [...ids, directUserId]);
      }
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="chat-app">
      <div className="uae-accent-line" aria-hidden="true" />
      <header className="app-header">
        <div className="brand">
          <h1>SafeChat AI</h1>
          <span className="security-pill" title="AES-256 encrypted at rest & AI moderated">
            <span className="status-dot" aria-hidden="true" />
            Protected
          </span>
        </div>
        <span className="header-user">{me.name}</span>
        {me.role === 'admin' && (
          <button type="button" onClick={() => setShowAdmin((open) => !open)}>
            {showAdmin ? 'Back to chat' : 'Admin dashboard'}
          </button>
        )}
        {!showAdmin && (
          <button type="button" onClick={() => setShowPanel((open) => !open)}>
            {showPanel ? 'Hide profile' : 'Profile & friends'}
          </button>
        )}
        <button type="button" onClick={onLogout}>Sign out</button>
      </header>
      {showAdmin ? <AdminDashboard onCoursesChanged={refreshChannels} /> : (
        <div className={`chat-body mobile-${mobileView}`}>
          <ChannelList
            channels={channels}
            activeId={activeChannel}
            seenByChannel={seenByChannel}
            onSelect={selectChannel}
          />
          <main className="chat-main">
            {current && (
              <div className="chat-title">
                <div className="chat-title-left">
                  <button type="button" className="mobile-back" onClick={() => setMobileView('chats')} aria-label="Back to chats">
                    Back
                  </button>
                  <div>
                    <h2>{directUserId ? current.name : `# ${current.name}`}</h2>
                    {current.member_count ? (
                      <span className="title-sub">{current.member_count} {current.member_count === 1 ? 'student' : 'students'} enrolled</span>
                    ) : null}
                  </div>
                </div>
                {directUserId && (
                  <button type="button" onClick={toggleBlock}>{isBlocked ? 'Unblock' : 'Block'}</button>
                )}
              </div>
            )}
            {loading && <p className="muted-meta chat-status" role="status">Loading messages...</p>}
            {error && <p className="panel-error chat-status" role="alert">{error}</p>}
            {notice && <p className="panel-notice chat-status" role="status">{notice}</p>}
            <MessagesArea
              messages={messages}
              loading={loading}
              channelName={current?.name}
              userName={userName}
              meId={me.id}
              isAdmin={me.role === 'admin'}
              busy={sending}
              reportingId={reportingId}
              editingId={editingId}
              onReport={(id) => { setEditingId(null); setReportingId(id); }}
              onSendReport={reportMessage}
              onCancelReport={() => setReportingId(null)}
              onStartEdit={(id) => { setReportingId(null); setEditingId(id); }}
              onSaveEdit={(id, text) => handleSaveEdit(id, text, false)}
              onCancelEdit={() => { setEditingId(null); if (warning?.editId) setWarning(null); }}
              onDelete={handleDeleteMessage}
            />
            <WarningArea
              warning={warning}
              busy={sending}
              onEdit={handleEdit}
              onRewrite={handleRewrite}
              onChooseImage={chooseImage}
              onSendAnyway={() => {
                if (warning?.image) sendImage(true);
                else if (warning?.editId) handleSaveEdit(warning.editId, warning.editText, true);
                else handleSend(true);
              }}
            />
            {image && (
              <div className="image-preview">
                <img src={image.url} alt="Selected image preview" />
                <div className="image-meta">
                  <strong>{image.file.name}</strong>
                  <span className="muted-meta">{formatFileSize(image.file.size)}</span>
                </div>
                <button type="button" className="primary-btn" disabled={sending} onClick={() => sendImage()}>Send image</button>
                <button type="button" disabled={sending} onClick={clearImage}>Cancel</button>
              </div>
            )}
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp"
              hidden
              onChange={handleImageChosen}
            />
            <MessageInput
              value={draft}
              onChange={handleDraftChange}
              onSend={() => handleSend()}
              onImage={chooseImage}
              busy={sending || loading}
              inputRef={inputRef}
            />
          </main>
          {(showPanel || mobileView === 'profile') && (
            <ProfilesAndFriends
              me={me}
              onProfileChange={onProfileChange}
              onMessage={openDirectChat}
              onChannelsChange={refreshChannels}
              onLogoutAll={onLogoutAll}
            />
          )}
        </div>
      )}
      <nav className="mobile-nav" aria-label="Mobile navigation">
        <button
          type="button"
          className={!showAdmin && mobileView !== 'profile' ? 'active' : ''}
          onClick={() => { setShowAdmin(false); setMobileView('chats'); }}
        >
          Chats
        </button>
        <button
          type="button"
          className={!showAdmin && mobileView === 'profile' ? 'active' : ''}
          onClick={() => { setShowAdmin(false); setMobileView('profile'); }}
        >
          Profile &amp; Friends
        </button>
        {me.role === 'admin' && (
          <button
            type="button"
            className={showAdmin ? 'active' : ''}
            onClick={() => setShowAdmin(true)}
          >
            Admin
          </button>
        )}
      </nav>
    </div>
  );
}

export default function App() {
  const [me, setMe] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const leaving = useRef(false);

  // The session has ended: it is older than 8 hours, or the password was changed on another device.
  useEffect(() => {
    const ended = () => {
      if (leaving.current) return;
      setMe(null);
      setError('Your session has ended. Please sign in again.');
    };
    window.addEventListener('safechat-session-ended', ended);
    return () => window.removeEventListener('safechat-session-ended', ended);
  }, []);

  useEffect(() => {
    let active = true;
    api('/me')
      .then((user) => { if (active) setMe(user); })
      .catch((err) => { if (active && err.status !== 401) setError('Could not connect to SafeChat. Check the backend.'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function logout() {
    setError('');
    leaving.current = true;
    try {
      await api('/logout', { method: 'POST' });
      setMe(null);
    } catch {
      leaving.current = false;
      setError('Could not sign out. Please try again.');
    }
  }

  async function logoutAll() {
    setError('');
    leaving.current = true;
    try {
      await api('/logout-all', { method: 'POST' });
      setMe(null);
    } catch {
      leaving.current = false;
      setError('Could not sign out all devices. Please try again.');
    }
  }

  if (loading) return <p className="muted-meta" style={{ padding: 24 }} role="status">Loading...</p>;
  return (
    <>
      {error && <p className="panel-error" style={{ margin: 12 }} role="alert">{error}</p>}
      {me?.role === 'admin' && !me.totp_enabled ? (
        <AdminTwoFactorSetup onEnabled={setMe} onLogout={logout} />
      ) : me ? (
        <Chat key={me.id} me={me} onProfileChange={setMe} onLogout={logout} onLogoutAll={logoutAll} />
      ) : (
        <Login onLogin={(user) => { leaving.current = false; setError(''); setMe(user); }} />
      )}
    </>
  );
}
