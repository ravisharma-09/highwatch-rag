"""FAISS vector store with chunk text + metadata kept alongside, persisted to DATA_DIR.

- index.faiss : IndexIDMap2(IndexFlatIP) -- exact cosine search over normalised vectors
- store.json  : {"chunks": {faiss_id: chunk}, "docs": {doc_id: doc state}, "next_id": int}
Each FAISS id maps to exactly one chunk, so a hit always resolves to its text and source document.
"""
import json
import threading
from pathlib import Path

import faiss
import numpy as np

from app import config

FILTER_KEYS = ("doc_id", "file_name", "folder", "mime_type")


class VectorStore:
    def __init__(self, data_dir: Path = config.DATA_DIR, dim: int | None = None):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.version = 0  # bumps on every change; used to invalidate the answer cache
        idx, meta = self.dir / "index.faiss", self.dir / "store.json"
        if idx.exists() and meta.exists():
            self.index = faiss.read_index(str(idx))
            m = json.loads(meta.read_text())
            self.chunks = {int(k): v for k, v in m["chunks"].items()}
            self.docs, self.next_id = m["docs"], m["next_id"]
        else:
            from app.embedding import embedder

            self.index = faiss.IndexIDMap2(faiss.IndexFlatIP(dim or embedder.dim()))
            self.chunks, self.docs, self.next_id = {}, {}, 0

    # ----- writes -----
    def upsert_doc(self, doc: dict, chunks: list[dict], vectors: np.ndarray) -> None:
        """Replace everything stored for doc['id'] with the new chunks."""
        with self.lock:
            self._remove_chunks(doc["id"])
            ids = np.arange(self.next_id, self.next_id + len(chunks), dtype="int64")
            self.next_id += len(chunks)
            if len(chunks):
                self.index.add_with_ids(vectors, ids)
            for i, c in zip(ids.tolist(), chunks):
                self.chunks[i] = c
            self.docs[doc["id"]] = {**doc, "chunk_ids": ids.tolist()}
            self.version += 1

    def update_doc_meta(self, doc_id: str, **fields) -> None:
        """Rename / move without re-embedding: rewrite metadata on the doc and its chunks."""
        with self.lock:
            d = self.docs[doc_id]
            d.update(fields)
            for i in d["chunk_ids"]:
                if "name" in fields:
                    self.chunks[i]["file_name"] = fields["name"]
                if "path" in fields:
                    self.chunks[i]["folder"] = fields["path"]
            self.version += 1

    def remove_doc(self, doc_id: str) -> None:
        with self.lock:
            self._remove_chunks(doc_id)
            self.docs.pop(doc_id, None)
            self.version += 1

    def _remove_chunks(self, doc_id: str) -> None:
        old = self.docs.get(doc_id, {}).get("chunk_ids", [])
        if old:
            self.index.remove_ids(np.array(old, dtype="int64"))
            for i in old:
                self.chunks.pop(i, None)

    def save(self) -> None:
        with self.lock:
            faiss.write_index(self.index, str(self.dir / "index.faiss.tmp"))
            (self.dir / "store.json.tmp").write_text(json.dumps(
                {"chunks": self.chunks, "docs": self.docs, "next_id": self.next_id}))
            # rename is atomic, so a crash mid-save never leaves a half-written index
            (self.dir / "index.faiss.tmp").replace(self.dir / "index.faiss")
            (self.dir / "store.json.tmp").replace(self.dir / "store.json")

    # ----- reads -----
    def find_by_hash(self, content_hash: str) -> dict | None:
        return next((d for d in self.docs.values() if d.get("content_hash") == content_hash), None)

    def search(self, qvec: np.ndarray, k: int, filters: dict | None = None) -> list[dict]:
        """Top-k chunks by cosine score. Filters are exact matches on chunk metadata."""
        with self.lock:
            if self.index.ntotal == 0:
                return []
            params = None
            if filters:
                allowed = [i for i, c in self.chunks.items() if all(c.get(f) == v for f, v in filters.items())]
                if not allowed:
                    return []
                params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(np.array(allowed, dtype="int64")))
            scores, ids = self.index.search(qvec.reshape(1, -1), k, params=params)
            return [{**self.chunks[i], "score": float(s)} for s, i in zip(scores[0], ids[0]) if i != -1]

    def stats(self) -> dict:
        return {"documents": len(self.docs), "chunks": int(self.index.ntotal)}
