"""NFR-03: password policy, the Argon2 concurrency cap, tokens and pseudonyms."""

import threading
import time

import pytest

from rfa.security.passwords import HashingBusy, PasswordHasher, password_problems
from rfa.security.tokens import actor_ref, csrf_matches, new_session_token, token_digest


def test_password_policy():
    assert password_problems("Tangerine-Sky-4417", "ana") == []
    assert "at least 12 characters" in password_problems("short", "ana")
    assert "must not contain the username" in password_problems("ana.one-secret-123", "ana.one")
    assert "not a common password" in password_problems("password123", "x", min_length=8)
    assert "at least 5 different characters" in password_problems("aaaabbbbaaaa", "x")


def test_hash_and_verify():
    hasher = PasswordHasher()
    h = hasher.hash("Tangerine-Sky-4417")
    assert hasher.verify(h, "Tangerine-Sky-4417") and not hasher.verify(h, "wrong")
    assert not hasher.verify(None, "anything")  # unknown user: same cost, always false


def test_hashing_cap_refuses_after_the_wait():
    hasher = PasswordHasher(slots=1, wait_s=0.05)
    release = threading.Event()

    def hold():
        hasher._run(lambda: release.wait(2))

    t = threading.Thread(target=hold)
    t.start()
    time.sleep(0.05)
    with pytest.raises(HashingBusy):
        hasher.hash("Tangerine-Sky-4417")
    release.set()
    t.join()
    assert hasher.max_active == 1


def test_tokens_and_pseudonyms():
    token, digest = new_session_token()
    assert len(token) >= 43 and token_digest(token) == digest and len(digest) == 32
    assert csrf_matches("abc", "abc") and not csrf_matches("abc", None) and not csrf_matches("abc", "abd")
    assert actor_ref("pepper", "user-1") == actor_ref("pepper", "user-1") != actor_ref("other", "user-1")
