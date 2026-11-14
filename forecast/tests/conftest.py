import numpy as np
import pytest


def make_series(n: int, *, kind: str = "seasonal", seed: int = 7) -> list[float]:
    rng = np.random.default_rng(seed)
    m = np.arange(n)
    if kind == "seasonal":
        y = 80 + 6 * np.sin(2 * np.pi * m / 12) + rng.normal(0, 0.8, n)
    elif kind == "stable":
        y = 85 + rng.normal(0, 1.2, n)
    elif kind == "low":
        y = 2 + rng.normal(0, 1.0, n)
    else:
        raise ValueError(kind)
    return [float(v) for v in np.clip(y, 0, 100)]


def months(n: int, start: str = "2021-11") -> list[str]:
    year, month = map(int, start.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out


@pytest.fixture
def calibration_rows():
    return [{"h": h, "q10": -1.2 - 0.05 * h, "q90": 1.1 + 0.05 * h} for h in range(1, 13)]
