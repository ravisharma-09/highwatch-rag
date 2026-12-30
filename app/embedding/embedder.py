"""SentenceTransformers embeddings. The same model embeds chunks and queries, so vectors are comparable."""
from functools import lru_cache

import numpy as np

from app import config


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(config.EMBED_MODEL)


def dim() -> int:
    return _model().get_embedding_dimension()


def embed_texts(texts: list[str]) -> np.ndarray:
    """Batch-embed texts. Vectors are L2-normalised, so inner product = cosine similarity."""
    if not texts:
        return np.zeros((0, dim()), dtype="float32")
    return _model().encode(texts, batch_size=config.EMBED_BATCH, normalize_embeddings=True,
                           convert_to_numpy=True, show_progress_bar=False).astype("float32")


@lru_cache(maxsize=1024)
def _embed_query_cached(query: str) -> bytes:
    return embed_texts([query])[0].tobytes()


def embed_query(query: str) -> np.ndarray:
    """Query embedding, cached: repeated questions skip the model."""
    return np.frombuffer(_embed_query_cached(query.strip()), dtype="float32")
