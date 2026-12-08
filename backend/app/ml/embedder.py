"""Sentence embeddings with all-MiniLM-L6-v2 (384 dimensions) through fastembed/ONNX Runtime.

The model is loaded lazily on first use and shared by the whole process. Vectors are
L2-normalised, so a dot product is the cosine similarity.
"""
import logging
import threading
from collections import OrderedDict

import numpy as np

from app.config import settings

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DIM = 384
log = logging.getLogger("interviewai.ml")

_lock = threading.Lock()
_model = None
_failed = False
_cache: OrderedDict[str, np.ndarray] = OrderedDict()
_CACHE_SIZE = 2048


def _load():
    global _model, _failed
    if _model is not None or _failed or not settings.ml_enabled:
        return _model
    with _lock:
        if _model is None and not _failed:
            try:
                from fastembed import TextEmbedding

                _model = TextEmbedding(model_name=MODEL_NAME, cache_dir=str(settings.ml_cache_dir))
            except Exception as exc:  # missing package, no network on first run, corrupt cache
                _failed = True
                log.warning("Embedding model unavailable (%s); using fallbacks", type(exc).__name__)
    return _model


def available() -> bool:
    return _load() is not None


def embed(texts: list[str], batch_size: int = 64) -> np.ndarray | None:
    """Normalised embeddings, one row per text, or None if the model is unavailable."""
    model = _load()
    if model is None:
        return None
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32)
    clean = [(t or "").strip()[:4000] or "." for t in texts]
    missing = [t for t in dict.fromkeys(clean) if t not in _cache]
    if missing:
        vectors = np.asarray(list(model.embed(missing, batch_size=batch_size)), dtype=np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-9)
        with _lock:
            for text, vector in zip(missing, vectors):
                _cache[text] = vector
                _cache.move_to_end(text)
            while len(_cache) > _CACHE_SIZE:
                _cache.popitem(last=False)
    # Large batches (training) may exceed the cache; recompute anything evicted.
    out = []
    for text in clean:
        vector = _cache.get(text)
        if vector is None:
            vector = np.asarray(next(iter(model.embed([text]))), dtype=np.float32)
            vector /= max(float(np.linalg.norm(vector)), 1e-9)
        out.append(vector)
    return np.vstack(out)


def embed_uncached(texts: list[str], batch_size: int = 64) -> np.ndarray | None:
    """For bulk training data: no cache churn."""
    model = _load()
    if model is None:
        return None
    vectors = np.asarray(list(model.embed([(t or ".")[:4000] for t in texts], batch_size=batch_size)), dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-9)
