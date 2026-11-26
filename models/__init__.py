"""The three model calls the assistant makes, behind one interface.

Two implementations, picked by config.MODELS:
  cloudflare.py  Workers AI: over its REST API (indexer, app.py) or the Worker's AI binding
  local.py       fastembed for embed and rerank, Ollama for generate

Answers (rag/) and labels (indexer/) only ever call these methods, so switching to a local model
changes nothing else. Keep the embedding model the same as the one the index was built with: the
indexer re-embeds everything when the manifest's model differs.
"""
from typing import Protocol


class Models(Protocol):
    name: dict  # {"embed": ..., "rerank": ..., "generate": ...}: recorded in the index manifest

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One unit-length vector per text (bge-small-en-v1.5, mean pooling)."""

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        """A relevance score per text, in the order given (bge-reranker-base). Higher is better."""

    async def generate(self, system: str, user: str, schema: dict, temperature: float = 0.1, max_tokens: int = 1200) -> str | dict:
        """The model's reply: a JSON object matching `schema`, as a dict or JSON text."""


class OutOfQuota(Exception):
    """The model provider's usage allowance is used up; the API answers 429 "try again later"."""


def load(kind=None):
    """The models config.MODELS names, for code running in ordinary Python (not the Worker)."""
    import config

    kind = kind or config.MODELS
    if kind == "cloudflare":
        from .cloudflare import http_models

        return http_models()
    if kind == "local":
        from .local import LocalModels

        return LocalModels(config.LOCAL_MODELS)
    raise ValueError(f"config.MODELS must be 'cloudflare' or 'local', not {kind!r}")
