"""Answering a question from the index: retrieval, the prompt, and checking the model's claims.

Standard library only, so it runs unchanged in a Cloudflare Python Worker, in app.py and in tests.
"""
from .assistant import answer
from .retrieval import Corpus

__all__ = ["answer", "Corpus"]
