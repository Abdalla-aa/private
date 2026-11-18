"""Embedding adapters (I11): Ollama ``bge-m3`` and a labelled, deterministic hashing stand-in.

The hashing embedder is NOT semantic: it hashes normalised word unigrams and bigrams into 1,024 dimensions. It
exists so that the full pipeline (vector columns, exact and HNSW search, rank fusion) runs and is testable on
machines without a model.

Every stored vector records the ``name`` of the embedder that produced it (``bge-m3``, or ``hashing-1024 (mock)``
for the stand-in), and retrieval compares only vectors of the model in use: two models' vectors are not comparable.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from itertools import pairwise
from typing import Protocol

import httpx

DIMS = 1024
_TASHKEEL = re.compile(r"[ً-ْٰـ]")
_TOKEN = re.compile(r"[\w؀-ۿ]+", re.UNICODE)


class EmbeddingUnavailable(RuntimeError):
    """The embedding model could not be reached or answered with an unusable response."""


class Embedder(Protocol):
    """Turns texts into vectors for retrieval; ``is_mock`` marks the hashing stand-in."""

    name: str
    is_mock: bool

    def embed(self, texts: list[str], timeout_s: float) -> list[list[float]]:
        """One vector per text; raises EmbeddingUnavailable when the model cannot answer in time."""
        ...


def normalise_arabic(text: str) -> str:
    """Remove diacritics and unify common Arabic letter variants, so spelling differences still match."""
    text = _TASHKEEL.sub("", text)
    return text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")


def tokens(text: str) -> list[str]:
    """Lower-cased word tokens of ``text`` after Arabic normalisation."""
    return [t for t in _TOKEN.findall(normalise_arabic(text.lower())) if len(t) > 1 or t.isdigit()]


class HashingEmbedder:
    """Labelled stand-in embedder: hashed word and bigram features, 1,024 dimensions; no model involved."""

    name = "hashing-1024 (mock)"
    is_mock = True

    def _vector(self, text: str) -> list[float]:
        toks = tokens(text)
        feats = Counter(toks + [f"{a}_{b}" for a, b in pairwise(toks)] + ["__bias__"])
        vec = [0.0] * DIMS
        for feat, tf in feats.items():
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "little") % DIMS
            sign = 1.0 if digest[4] & 1 else -1.0
            vec[index] += sign * (1.0 + math.log(tf))
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: list[str], timeout_s: float = 0.0) -> list[list[float]]:
        """Hashed feature vectors for ``texts``; deterministic and instant."""
        return [self._vector(t) for t in texts]


class OllamaEmbedder:
    """``POST /api/embed`` on Ollama with ``bge-m3`` (dense, 1,024-d, L2-normalised)."""

    is_mock = False

    def __init__(
        self, base_url: str, model: str = "bge-m3", batch_size: int = 32, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = model
        self.batch_size = batch_size
        self._transport = transport

    def embed(self, texts: list[str], timeout_s: float = 3.0) -> list[list[float]]:
        """bge-m3 embeddings from Ollama, sent in batches; raises EmbeddingUnavailable on an error or timeout."""
        out: list[list[float]] = []
        try:
            with httpx.Client(base_url=self.base_url, timeout=timeout_s, transport=self._transport) as client:
                for start in range(0, len(texts), self.batch_size):
                    batch = texts[start : start + self.batch_size]
                    res = client.post("/api/embed", json={"model": self.model, "input": batch})
                    res.raise_for_status()
                    vectors = res.json().get("embeddings")
                    if not isinstance(vectors, list) or len(vectors) != len(batch):
                        raise EmbeddingUnavailable("unexpected embedding response shape")
                    for vec in vectors:
                        if len(vec) != DIMS:
                            raise EmbeddingUnavailable(f"expected {DIMS} dimensions, got {len(vec)}")
                        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
                        out.append([float(v) / norm for v in vec])
        except (httpx.HTTPError, ValueError) as exc:
            raise EmbeddingUnavailable(str(exc)) from exc
        return out
