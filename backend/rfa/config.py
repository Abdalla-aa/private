"""Runtime configuration.

Every setting comes from an ``RFA_*`` environment variable (see ``.env.example``). Secrets are never read from
plain settings in production: ``Settings.secret(name)`` looks for ``RFA_<NAME>``, then the file named by
``RFA_<NAME>_FILE``, then ``<RFA_SECRETS_DIR>/<name>`` (Docker secrets are mounted at ``/run/secrets``).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from psycopg.conninfo import make_conninfo
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DbRole = Literal["api", "worker", "ingest", "retention", "scheduler", "migrator"]

# Per-role statement timeouts (H.1 timeout order): api handlers are short, background roles may run longer.
_STATEMENT_TIMEOUT_MS: dict[str, int] = {
    "api": 5_000,
    "worker": 30_000,
    "scheduler": 30_000,
    "ingest": 600_000,
    "retention": 600_000,
    "migrator": 600_000,
}


class ConfigError(RuntimeError):
    """A required setting or secret is missing or invalid."""


class Settings(BaseSettings):
    """All runtime settings. Defaults suit the Docker Compose stack; tests override them."""

    model_config = SettingsConfigDict(env_prefix="RFA_", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    manifest_id: str = "rm-dev"
    secrets_dir: Path = Path("/run/secrets")
    log_level: str = "INFO"

    # Database
    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "rfa"
    db_pool_max: int = 10

    # Forecast service (I4)
    forecast_url: str = "http://forecast:8100"
    forecast_timeout_s: float = 2.5
    forecast_policy: str = "auto-cv-v2"
    forecast_cache_ttl_h: int = 24
    large_movement_points: float = 15.0
    default_threshold_pct: float = 65.0

    # LLM and embeddings (I10, I11). "mock" is a deterministic stand-in for machines without a model; it is
    # labelled as such in every result and in the UI, and is never presented as AI output.
    llm_mode: Literal["ollama", "mock"] = "mock"
    llm_url: str = "http://llm:11434"
    llm_model: str = "qwen2.5:7b-instruct-q4_K_M"
    llm_num_ctx: int = 4096
    llm_num_predict: int = 768
    llm_temperature: float = 0.2
    # v4 is the prompt the December 2026 evaluation pre-registered; v5 (the answer format and the meaning of each
    # status written out) exists for the labelled exploratory run only (eval/README.md, VALIDATION.md 3.4).
    prompt_version: Literal["v4", "v5"] = "v4"
    embed_mode: Literal["ollama", "hashing"] = "hashing"
    embed_model: str = "bge-m3"
    embed_timeout_s: float = 3.0

    # Kill switch (D.2.6): off hides the assistant; dashboards, forecasts and template briefs keep working.
    assistant_enabled: bool = True

    # Assistant admission and deadlines (H.1)
    job_max_active: int = 2
    job_max_waiting: int = 2
    job_deadline_s: float = 45.0
    job_fixed_overhead_s: float = 7.3
    job_g_default_s: float = 15.0
    job_g_max_default_s: float = 20.0
    job_min_samples: int = 10
    breaker_failures: int = 3
    breaker_open_s: int = 60
    worker_poll_s: float = 0.2
    reaper_stale_s: int = 60

    # Sessions and passwords (ADR-07, NFR-03)
    session_idle_min: int = 30
    session_absolute_h: int = 8
    cookie_secure: bool = True
    hash_slots: int = 4
    hash_wait_s: float = 2.0
    login_free_failures: int = 3
    min_password_length: int = 12

    # Files
    artifacts_dir: Path = Path("/srv/rfa/artifacts")
    deletion_log: Path = Path("/srv/backups/deletion-log.jsonl")
    documents_dir: Path | None = None

    # Scheduler
    ingest_cron_hour: int = 2
    purge_cron_hour: int = 3
    purge_cron_minute: int = 30
    probe_url: str = "https://edge:443"
    probe_interval_s: int = 60
    probe_verify_tls: bool = False
    retention_days_results: int = 90
    retention_days_raw: int = 7

    # Data
    generator_seed: int = 20261006
    units: int = Field(default=50, ge=1, le=98)

    def secret(self, name: str, *, required: bool = True) -> str:
        """Return a secret by name from the environment, a ``*_FILE`` path or the secrets directory."""
        key = f"RFA_{name.upper()}"
        if os.environ.get(key):
            return os.environ[key].strip()
        file_override = os.environ.get(f"{key}_FILE")
        path = Path(file_override) if file_override else self.secrets_dir / name
        try:
            value = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            if required:
                raise ConfigError(f"secret '{name}' is missing: set {key}, {key}_FILE or create {path}") from None
            return ""
        if required and not value:
            raise ConfigError(f"secret '{name}' is empty ({path})")
        return value

    def dsn(self, role: DbRole) -> str:
        """libpq connection string for one database role, with that role's statement timeout."""
        return make_conninfo(
            host=self.db_host,
            port=self.db_port,
            dbname=self.db_name,
            user=f"rfa_{role}",
            password=self.secret(f"db_{role}_password"),
            application_name=f"rfa-{role}",
            connect_timeout=5,
            options=f"-c statement_timeout={_STATEMENT_TIMEOUT_MS[role]}",
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings (cached). Tests call ``get_settings.cache_clear()`` after changing the environment."""
    return Settings()
