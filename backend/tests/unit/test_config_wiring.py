"""Every setting that .env.example offers an operator must reach the containers through compose.yaml.

Compose passes a variable from .env into a container only where compose.yaml interpolates it; a setting that is
documented but not interpolated silently does nothing (the assistant kill switch once did exactly that).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_every_setting_in_env_example_is_passed_by_compose():
    offered = set(re.findall(r"^(RFA_[A-Z0-9_]+)=", (ROOT / ".env.example").read_text(), re.MULTILINE))
    interpolated = set(re.findall(r"\$\{(RFA_[A-Z0-9_]+)", (ROOT / "compose.yaml").read_text()))
    assert offered, "no RFA_* settings found in .env.example"
    assert offered - interpolated == set()


def test_the_kill_switch_reaches_api_and_worker():
    compose = (ROOT / "compose.yaml").read_text()
    anchor = compose.split("environment: &backend-env", 1)[1].split("depends_on:", 1)[0]
    assert "RFA_ASSISTANT_ENABLED: ${RFA_ASSISTANT_ENABLED:-true}" in anchor
