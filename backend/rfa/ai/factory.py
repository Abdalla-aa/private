"""Build the configured model adapters (Ollama in production, labelled mocks elsewhere)."""

from __future__ import annotations

import os

from rfa.ai.embed import Embedder, HashingEmbedder, OllamaEmbedder
from rfa.ai.llm import ChatModel, MockChat, OllamaChat
from rfa.config import Settings


def make_llm(settings: Settings) -> ChatModel:
    """The chat model for ``RFA_LLM_MODE``: Ollama, or the labelled mock (the default without a GPU)."""
    if settings.llm_mode == "ollama":
        return OllamaChat(
            settings.llm_url,
            settings.llm_model,
            num_ctx=settings.llm_num_ctx,
            num_predict=settings.llm_num_predict,
            temperature=settings.llm_temperature,
        )
    return MockChat(delay_s=float(os.environ.get("RFA_MOCK_LLM_DELAY_S", "0.8")))


def make_embedder(settings: Settings) -> Embedder:
    """The embedder for ``RFA_EMBED_MODE``: Ollama bge-m3, or the labelled hashing stand-in."""
    if settings.embed_mode == "ollama":
        return OllamaEmbedder(settings.llm_url, settings.embed_model)
    return HashingEmbedder()
