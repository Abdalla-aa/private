"""Shared runtime objects for request handling (built once at API start-up)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rfa.config import Settings
from rfa.db import Database
from rfa.security.passwords import PasswordHasher
from rfa.security.tokens import actor_ref
from rfa.services.forecasting import ForecastingService


@dataclass
class Principal:
    """The authenticated caller of one request."""

    user_id: str
    username: str
    role: str
    units: list[str]
    csrf_token: str
    must_change_password: bool
    token_sha256: bytes
    absolute_expiry: datetime
    actor_ref: str


@dataclass
class AppContext:
    """Everything a request handler needs: settings, database, password hasher, forecasting and the pepper."""

    settings: Settings
    db: Database
    hasher: PasswordHasher
    forecasting: ForecastingService
    pepper: str

    def actor(self, user_id: str) -> str:
        """The audit pseudonym for a user id (HMAC with the pepper), so logs never hold user ids."""
        return actor_ref(self.pepper, user_id)
