"""auth.py -- passwords, tokens and rate limits.

Passwords: PBKDF2-HMAC-SHA256, 600 000 iterations (OWASP 2023 guidance for
PBKDF2-SHA256), a random 16-byte salt per password, compared in constant time.
Only the hash is in the configuration file.

Tokens: random 32 bytes, sent by the browser in a header (X-Auth for staff,
X-Token for pupils), never in a cookie. A header is not sent by the browser on
its own, so a page on another site cannot make a request in the teacher's
name -- there is no cross-site request forgery to defend against.

  * Staff tokens are stored as their SHA-256 in the database, so a restart does
    not log teachers out mid-lesson, and a stolen database copy holds no usable
    token.
  * Pupil tokens live in memory only. Storing them would write the pseudonym of
    a pupil who has not agreed to anything; after a restart the pupil's page
    logs in again with the codes it holds, exactly as in the kit.

Rate limits are in memory, per key, over a sliding window. A whole class sits
behind one school address, so the per-address limits are generous and the
per-code limits are the strict ones.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque

ITERATIONS = 600_000


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str, iterations: int = ITERATIONS, min_len: int = 10) -> str:
    if len(password) < min_len:
        raise ValueError(f"heslo musí mať aspoň {min_len} znakov")
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, dk = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"),
                                  _unb64(salt), int(it))
        return hmac.compare_digest(got, _unb64(dk))
    except (ValueError, TypeError):
        return False


# A hash computed once, used to spend the same time on an unknown user code as
# on a known one, so the response time does not tell which teacher codes exist.
_DUMMY = None


def dummy_verify(password: str) -> None:
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password("x" * 16)
    verify_password(password, _DUMMY)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class RateLimiter:
    """At most `limit` events per `window` seconds per key."""

    def __init__(self):
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> bool:
        """Record one event; False when the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                q = self._hits[key] = deque()
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 50_000:          # bound memory under a flood
                for k in [k for k, v in self._hits.items() if not v][:10_000]:
                    self._hits.pop(k, None)
            return True

    def blocked(self, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return False
            while q and now - q[0] > window:
                q.popleft()
            return len(q) >= limit

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
