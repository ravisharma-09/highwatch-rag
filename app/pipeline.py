"""Incremental sync: Drive -> download -> extract/clean/chunk -> embed -> FAISS.

Only new or changed files are re-embedded. A file whose bytes did not change but whose name or folder
did is updated in place. Files that disappeared from Drive (deleted, trashed, moved out) are removed.
"""
import hashlib
import re
import time

from app import config
from app.connectors.drive import DriveError
from app.embedding.embedder import embed_texts
from app.processing.document_processor import ExtractionError, process
from app.search.vector_store import VectorStore


def _raw_path(doc_id: str, name: str):
    return config.DATA_DIR / "raw" / f"{doc_id}_{re.sub(r'[^\w.-]+', '_', name)}"


def _label(f: dict) -> str:
    return f"{f['path']}/{f['name']}".lstrip("/")


def sync(connector, store: VectorStore) -> dict:
    t0 = time.time()
    report = {"added": [], "updated": [], "renamed": [], "deleted": [], "unchanged": 0, "skipped": []}
    files, report["skipped"] = connector.list_files()
    (config.DATA_DIR / "raw").mkdir(parents=True, exist_ok=True)

    for f in files:
        old = store.docs.get(f["id"])
        moved = old and (old["name"], old["path"]) != (f["name"], f["path"])
        if old and old["checksum"] == f["checksum"]:
            if moved:
                _rename(store, old, f, report)
            else:
                report["unchanged"] += 1
            continue
        try:
            data = connector.download(f)
        except DriveError as e:
            report["skipped"].append({"file": _label(f), "reason": str(e)})
            continue
        content_hash = hashlib.sha256(data).hexdigest()
        if old and old["content_hash"] == content_hash:  # Drive metadata changed, content did not
            store.update_doc_meta(f["id"], checksum=f["checksum"], modified=f["modified"])
            if moved:
                _rename(store, old, f, report)
            else:
                report["unchanged"] += 1
            continue
        dup = store.find_by_hash(content_hash)
        if dup and dup["id"] != f["id"]:
            report["skipped"].append({"file": _label(f), "reason": f"duplicate of {_label(dup)}"})
            continue
        try:
            _, chunks = process(f, data)
        except ExtractionError as e:
            if old:  # it was indexed before; its old text is now stale
                store.remove_doc(f["id"])
            report["skipped"].append({"file": _label(f), "reason": str(e)})
            continue
        # The file name is embedded with the text: "Refund_Policy.pdf" helps match "refund policy?".
        vectors = embed_texts([f"{c['file_name']}\n{c['chunk_text']}" for c in chunks])
        _raw_path(f["id"], f["name"]).write_bytes(data)
        if old and old["name"] != f["name"]:
            _raw_path(f["id"], old["name"]).unlink(missing_ok=True)
        store.upsert_doc({**f, "content_hash": content_hash}, chunks, vectors)
        report["updated" if old else "added"].append({"file": _label(f), "chunks": len(chunks)})

    listed = {f["id"] for f in files}
    for doc_id in [d for d in store.docs if d not in listed]:
        doc = store.docs[doc_id]
        store.remove_doc(doc_id)
        _raw_path(doc_id, doc["name"]).unlink(missing_ok=True)
        report["deleted"].append({"file": _label(doc)})

    store.save()
    report.update(store.stats(), duration_s=round(time.time() - t0, 2))
    return report


def _rename(store: VectorStore, old: dict, f: dict, report: dict) -> None:
    before = _label(old)
    src = _raw_path(f["id"], old["name"])
    if src.exists():
        src.replace(_raw_path(f["id"], f["name"]))
    store.update_doc_meta(f["id"], name=f["name"], path=f["path"], checksum=f["checksum"], modified=f["modified"])
    report["renamed"].append({"from": before, "to": _label(f)})
