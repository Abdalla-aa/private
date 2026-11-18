"""Password hashing (Argon2id) with a concurrency cap, and the password policy.

Argon2id costs 64 MiB per hash. Without a cap, a burst of logins multiplies that (V2c measured 1,988 MB for 30
concurrent hashes versus 324 MB with the cap), so at most ``slots`` hashes run at once; a caller that waits longer
than ``wait_s`` gets ``HashingBusy`` and the API answers 429.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from argon2 import PasswordHasher as _Argon2
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_COMMON = {
    "password",
    "password123",
    "123456789012",
    "qwertyuiopas",
    "letmein12345",
    "changeme1234",
    "administrator",
    "welcome12345",
    "iloveyou1234",
    "passw0rd1234",
    "rfa-password",
}


class HashingBusy(RuntimeError):
    """All hashing slots stayed busy for longer than the configured wait."""


class PasswordHasher:
    """Argon2id hasher limited to ``slots`` concurrent operations."""

    def __init__(self, slots: int = 4, wait_s: float = 2.0) -> None:
        self._sem = threading.BoundedSemaphore(slots)
        self._wait_s = wait_s
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self._argon = _Argon2(time_cost=3, memory_cost=65_536, parallelism=4)
        # Verifying against a fixed hash for unknown users keeps the timing of "no such user" and "wrong password"
        # the same, so login responses do not reveal which usernames exist.
        self._dummy_hash = self._argon.hash("dummy-password-for-timing")

    def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        if not self._sem.acquire(timeout=self._wait_s):
            raise HashingBusy("password hashing is at capacity")
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            return fn(*args)
        finally:
            with self._lock:
                self.active -= 1
            self._sem.release()

    def hash(self, password: str) -> str:
        """Argon2id hash of ``password``, waiting for one of the limited hashing slots."""
        return str(self._run(self._argon.hash, password))

    def verify(self, password_hash: str | None, password: str) -> bool:
        """True when the password matches; always spends one Argon2 verification."""
        target = password_hash or self._dummy_hash

        def _check() -> bool:
            try:
                return bool(self._argon.verify(target, password))
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                return False

        ok = bool(self._run(_check))
        return ok and password_hash is not None


def password_problems(password: str, username: str, min_length: int = 12) -> list[str]:
    """Return the reasons a new password is rejected (empty list = acceptable)."""
    problems: list[str] = []
    if len(password) < min_length:
        problems.append(f"at least {min_length} characters")
    if password.lower() in _COMMON:
        problems.append("not a common password")
    if username and username.lower() in password.lower():
        problems.append("must not contain the username")
    if len(set(password)) < 5:
        problems.append("at least 5 different characters")
    return problems
