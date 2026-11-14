#!/usr/bin/env python3
"""Scan the files tracked by git for credentials (NFR-03/NFR-04: no secrets in the repository).

High-signal patterns only (private keys, cloud and VCS tokens, JWTs, credentials in URLs, demo passwords), plus a
check that local secret locations (secrets/, .env, .dev/) are not tracked. Test fixtures may hold obviously fake
passwords; they are listed in ALLOWED with the reason. Exit 1 on any finding.

    python scripts/secret_scan.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "Anthropic or OpenAI key": re.compile(r"\b(?:sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{40,})\b"),
    "JSON web token": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    "credentials in a URL": re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s:@]{6,}@"),
    "demo account password": re.compile(r"\bDemo-[A-Za-z0-9_-]{12}\b"),
}
FORBIDDEN_PATHS = ("secrets/", ".dev/", "backups/", "artifacts/")
FORBIDDEN_FILES = (".env",)
ALLOWED = {
    # path: reason
    "scripts/secret_scan.py": "the patterns themselves",
}


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def main() -> int:
    findings: list[str] = []
    files = tracked()
    for path in files:
        if path.startswith(FORBIDDEN_PATHS) or Path(path).name in FORBIDDEN_FILES:
            findings.append(f"{path}: local secret location is tracked by git")
            continue
        if path in ALLOWED:
            continue
        full = ROOT / path
        try:
            text = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for name, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{path}:{line}: {name}")
    if findings:
        print("secret scan failed:\n  " + "\n  ".join(findings))
        return 1
    print(f"secret scan passed: {len(files)} tracked files, {len(PATTERNS)} patterns, no findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
