"""Fake embedder for tests: a bag-of-words vector. Deterministic, instant, no download."""
import re
import zlib

import numpy as np

DIM = 256


def _vec(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    for w in re.findall(r"[a-z0-9+#.]+", text.lower()):
        v[zlib.crc32(w.encode()) % DIM] += 1.0
    return v


class FakeEmbedder:
    def embed_passages(self, texts):
        return np.stack([_vec(t) for t in texts])

    def embed_queries(self, texts):
        return np.stack([_vec(t) for t in texts])
