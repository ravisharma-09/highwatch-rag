"""HTTP API: POST /sync-drive, POST /ask, plus small read-only helpers."""
import threading
import uuid

from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app import config, pipeline, rag
from app.connectors.drive import DriveError, get_connector
from app.search.vector_store import VectorStore

router = APIRouter()
_store: VectorStore | None = None
_sync_lock = threading.Lock()
_jobs: dict[str, dict] = {}


def store() -> VectorStore:
    global _store
    if _store is None:
        _store = VectorStore()
    return _store


class Filters(BaseModel):
    folder: str | None = Field(None, examples=["Policies"])
    file_name: str | None = None
    doc_id: str | None = None
    mime_type: str | None = None


class AskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000, examples=["What is our refund policy?"])
    top_k: int = Field(config.TOP_K, ge=1, le=20)
    filters: Filters | None = None


class Citation(BaseModel):
    n: int
    file_name: str
    folder: str
    doc_id: str
    score: float
    text: str


class AskResponse(BaseModel):
    answer: str
    sources: list[str]
    citations: list[Citation] = []
    cached: bool = False


def _run_sync() -> dict:
    if not _sync_lock.acquire(blocking=False):
        raise HTTPException(409, "A sync is already running. Try again when it finishes.")
    try:
        return pipeline.sync(get_connector(), store())
    except DriveError as e:
        raise HTTPException(502, str(e)) from e
    finally:
        _sync_lock.release()


def _background(job_id: str) -> None:
    try:
        _jobs[job_id] = {"status": "done", "report": _run_sync()}
    except HTTPException as e:
        _jobs[job_id] = {"status": "failed", "error": e.detail}
    except Exception as e:  # never lose the reason a background job died
        _jobs[job_id] = {"status": "failed", "error": f"{type(e).__name__}: {e}"}


@router.post("/sync-drive")
async def sync_drive(background: bool = Query(False, description="Return at once and run the sync in the background")):
    """Fetch new/changed files from Google Drive and (re)index them. Unchanged files are skipped."""
    if background:
        if _sync_lock.locked():
            raise HTTPException(409, "A sync is already running.")
        job_id = uuid.uuid4().hex[:12]
        _jobs[job_id] = {"status": "running"}
        threading.Thread(target=_background, args=(job_id,), daemon=True).start()
        return {"job_id": job_id, "status": "running", "status_url": f"/sync-drive/{job_id}"}
    return await run_in_threadpool(_run_sync)


@router.get("/sync-drive/{job_id}")
def sync_status(job_id: str):
    if job_id not in _jobs:
        raise HTTPException(404, "Unknown sync job id.")
    return _jobs[job_id]


@router.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    """Answer a question from the indexed documents, with the source file names."""
    if store().stats()["chunks"] == 0:
        raise HTTPException(409, "No documents indexed yet. Call POST /sync-drive first.")
    filters = {k: v for k, v in (req.filters.model_dump() if req.filters else {}).items() if v}
    try:
        return await run_in_threadpool(rag.answer, store(), req.query, req.top_k, filters or None)
    except rag.LLMError as e:
        raise HTTPException(503, str(e)) from e


@router.get("/documents")
def documents():
    """What is currently indexed."""
    return [{"doc_id": d["id"], "file_name": d["name"], "folder": d["path"], "mime_type": d["mime_type"],
             "chunks": len(d["chunk_ids"]), "modified": d["modified"]} for d in store().docs.values()]


@router.get("/health")
def health():
    return {"status": "ok", "drive_auth": config.DRIVE_AUTH, "llm": config.LLM_MODEL, **store().stats()}
