"""Regression: a log call whose ``extra`` overwrites a LogRecord attribute raises KeyError, but only when the
level is enabled, so it slips past tests and the CLI and breaks the scheduler (found while bringing up the
Compose stack: the start-up ingestion crashed on ``extra={"message": ...}``). Check every literal ``extra``."""

import ast
import logging
from pathlib import Path

import pytest

RESERVED = set(logging.LogRecord("x", logging.INFO, "f", 1, "m", None, None).__dict__) | {"message", "asctime"}
PACKAGE = Path(__file__).resolve().parents[2] / "rfa"


def literal_extra_keys() -> list[tuple[str, int, str]]:
    found = []
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for kw in node.keywords:
                if kw.arg == "extra" and isinstance(kw.value, ast.Dict):
                    for key in kw.value.keys:
                        if isinstance(key, ast.Constant) and isinstance(key.value, str):
                            found.append((str(path.relative_to(PACKAGE.parent)), node.lineno, key.value))
    return found


def test_the_scan_finds_log_calls():
    assert len(literal_extra_keys()) > 10


@pytest.mark.parametrize(("where", "line", "key"), literal_extra_keys())
def test_extra_keys_do_not_overwrite_log_record_attributes(where, line, key):
    assert key not in RESERVED, f"{where}:{line} uses reserved LogRecord key {key!r} in extra"
