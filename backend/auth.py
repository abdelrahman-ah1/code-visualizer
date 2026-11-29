"""Sessions and rate limits for the public deployment (CODEVIZ_PUBLIC=1).

Sessions are signed cookies, not server-side rows: "v1.<user id>.<issued unix time>.<HMAC-SHA256>". The server still
looks the user up on every request, so disabling a user takes effect at once. Changing CODEVIZ_SECRET_KEY signs
everyone out.

CSRF: the cookie is SameSite=Lax and HttpOnly, every state-changing request must be a JSON POST, and the guard
requires an Origin header equal to the public origin on POST. A cross-site page can neither read the cookie nor send
a JSON POST with it (that needs a CORS preflight, which this server never answers), so no separate token is needed.
"""
from collections import defaultdict, deque
import hashlib
import hmac
import threading
import time

COOKIE = "codeviz_session"
MAX_AGE = 30 * 86400


class Signer:
    def __init__(self, secret):
        if not secret or len(secret) < 32:
            raise ValueError("CODEVIZ_SECRET_KEY must be at least 32 characters (try: python -c "
                             "\"import secrets; print(secrets.token_urlsafe(48))\")")
        self.key = secret.encode("utf-8")

    def _mac(self, payload):
        return hmac.new(self.key, payload.encode("ascii"), hashlib.sha256).hexdigest()

    def sign(self, user_id, now=None):
        payload = "v1.%d.%d" % (user_id, int(now if now is not None else time.time()))
        return payload + "." + self._mac(payload)

    def verify(self, value, now=None):
        """The user id in a valid, unexpired cookie value, else None."""
        try:
            version, uid, issued, mac = (value or "").split(".")
            payload = "%s.%s.%s" % (version, uid, issued)
            if version != "v1" or not hmac.compare_digest(mac, self._mac(payload)):
                return None
            age = (now if now is not None else time.time()) - int(issued)
            return int(uid) if 0 <= age <= MAX_AGE else None
        except (ValueError, TypeError):
            return None


class RateLimiter:
    """At most `limit` events per `window` seconds for each key (sliding window, in memory).

    One process only; the multi-runner setup (deployment plan, phase 4) moves this to Redis."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.events = defaultdict(deque)
        self.lock = threading.Lock()

    def blocked(self, key, now=None):
        """Like hit(), but only looks: counts nothing. 0 when another event would be allowed."""
        return self.hit(key, now, count=False)

    def hit(self, key, now=None, count=True):
        """Count one event. Returns 0 when allowed, else the seconds to wait before the next one is."""
        now = now if now is not None else time.monotonic()
        with self.lock:
            q = self.events[key]
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            if not count:
                return 0
            q.append(now)
            if len(self.events) > 100_000:   # forget idle keys so memory stays bounded
                for k in [k for k, v in self.events.items() if not v or now - v[-1] >= self.window]:
                    del self.events[k]
            return 0

    def clear(self):
        with self.lock:
            self.events.clear()
