"""Tiny RAG toolkit: chunking + local embeddings (fastembed) + cosine similarity (numpy).

Embeddings run on YOUR machine (no API quota, resume text never leaves the PC for this step).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Callable, Protocol, Sequence

import numpy as np

from app.config import BACKEND_DIR

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
MODELS_DIR = BACKEND_DIR / "models"  # git-ignored download cache (~67 MB, quantized ONNX)


class Embedder(Protocol):
    """Anything with these two methods can be used (tests pass a fake one)."""

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray: ...
    def embed_queries(self, texts: Sequence[str]) -> np.ndarray: ...


class FastEmbedder:
    def __init__(self, model_name: str = EMBED_MODEL) -> None:
        from fastembed import TextEmbedding  # heavy import, only when really used

        self.model = TextEmbedding(model_name=model_name, cache_dir=str(MODELS_DIR))

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        return np.array(list(self.model.passage_embed(list(texts))), dtype=np.float32)

    def embed_queries(self, texts: Sequence[str]) -> np.ndarray:
        # bge models work better when queries get the "query" prefix; query_embed adds it
        return np.array(list(self.model.query_embed(list(texts))), dtype=np.float32)


@lru_cache
def default_embedder() -> FastEmbedder:
    """Load the model once per process (loading takes a few seconds)."""
    return FastEmbedder()


def chunk_text(text: str, size: int = 40, overlap: int = 10) -> list[str]:
    """Split into windows of `size` words that overlap by `overlap` words.

    Overlap matters: a sentence cut at a chunk border still appears whole in the next chunk.
    """
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    words = text.split()
    if not words:
        return []
    step = size - overlap
    chunks = []
    for start in range(0, len(words), step):
        chunks.append(" ".join(words[start:start + size]))
        if start + size >= len(words):
            break
    return chunks


def cosine_matrix(queries: np.ndarray, passages: np.ndarray) -> np.ndarray:
    """cos(a, b) = a·b / (|a||b|). Returns shape (n_queries, n_passages)."""
    q = queries / (np.linalg.norm(queries, axis=1, keepdims=True) + 1e-10)
    p = passages / (np.linalg.norm(passages, axis=1, keepdims=True) + 1e-10)
    return q @ p.T


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def contains_term(text_norm: str, term: str) -> bool:
    """Whole-term match: 'go' must not match 'google', but 'c++' and 'node.js' work."""
    t = norm(term)
    if not t:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text_norm) is not None


EmbedderFactory = Callable[[], Embedder]
