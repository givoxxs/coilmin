"""The optional shared password: sessions and a brake on guessing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from .errors import ApiError
from .store import Store

COOKIE = "coilmin_session"
SESSION_DAYS = 30
WINDOW_SECONDS = 300.0
PER_CLIENT = 8  # wrong passwords per window from one address
OVERALL = 60  # and from all addresses together


class Access:
    def __init__(self, password: str | None, store: Store):
        self._password = password
        self._store = store
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    @property
    def required(self) -> bool:
        return self._password is not None

    def _hash(self, token: str) -> str:
        """Keyed with the password, so a new password signs everybody out."""
        return hmac.new((self._password or "").encode(), token.encode(), hashlib.sha256).hexdigest()

    def signed_in(self, token: str | None) -> bool:
        return not self.required or (token is not None and self._store.has_session(self._hash(token)))

    def try_password(self, client: str, password: str) -> bool:
        """Counts wrong guesses and refuses to look at any more of them once there were too many."""
        since = time.monotonic() - WINDOW_SECONDS
        for name in list(self._failures):
            times = self._failures[name]
            while times and times[0] < since:
                times.popleft()
            if not times:
                del self._failures[name]
        everyone = [t for times in self._failures.values() for t in times]
        mine = self._failures.get(client, ())
        if len(mine) >= PER_CLIENT or len(everyone) >= OVERALL:
            wait = int(min(mine if len(mine) >= PER_CLIENT else everyone) - since) + 1
            text = f"Too many wrong passwords. Please try again in {wait} seconds."
            raise ApiError(429, "too_many_attempts", text, {"Retry-After": str(wait)}, seconds=wait)
        # hashing first makes the length of the password invisible too
        given, right = (hashlib.sha256(p.encode()).digest() for p in (password, self._password or ""))
        if hmac.compare_digest(given, right):
            self._failures.pop(client, None)
            return True
        self._failures[client].append(time.monotonic())
        return False

    def open_session(self) -> str:
        token = secrets.token_urlsafe(32)
        expires = datetime.now(UTC) + timedelta(days=SESSION_DAYS)
        self._store.add_session(self._hash(token), expires.isoformat(timespec="milliseconds").replace("+00:00", "Z"))
        return token

    def close_session(self, token: str | None) -> None:
        if token:
            self._store.delete_session(self._hash(token))
