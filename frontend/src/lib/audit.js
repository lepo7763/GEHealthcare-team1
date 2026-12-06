// Audit trail helpers. The backend keeps the log (GET /api/audit/events);
// the UI reports sign-in/out and tags collection requests with the user.

// "jane.doe@gehealthcare.com" -> "Jane Doe"
export const nameFromEmail = (email) => {
  const local = String(email || '').split('@')[0];
  return local
    .split(/[._-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
};

export const userName = (user) => user?.name || nameFromEmail(user?.id);

// Headers that attribute a collection request to the signed-in user.
export const auditHeaders = (user) => {
  if (!user?.id) return {};
  return {
    'X-IoMT-User-Email': user.id,
    'X-IoMT-User-Name': userName(user),
  };
};

// Fire-and-forget: a backend that is down must not block signing in or out.
export const recordAuthEvent = (type, user) => {
  if (!user?.id) return;
  try {
    fetch(`/api/audit/${type}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: user.id, name: userName(user) }),
      keepalive: true,
    }).catch(() => {});
  } catch {
    // fetch itself unavailable; nothing to record.
  }
};
