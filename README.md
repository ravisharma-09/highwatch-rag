# Highwatch RAG: ChatGPT over your Google Drive

**Demo video (2:54):** [docs/demo.mp4](docs/demo.mp4). It shows the web UI running a live sync from a real Google Drive folder, then answering questions with sources and refusing the ones the documents can't answer. It also shows a folder filter and an incremental re-sync.

**Web UI:** open http://localhost:8000/ after starting the server. It has a sync button with a per-file report, plus a chat with source chips and the passages used.

A FastAPI service that syncs PDFs, Google Docs and text files from a Google Drive folder, then indexes them: it cleans and chunks the text, embeds it with SentenceTransformers and stores it in FAISS. It answers questions grounded in those documents and returns the source file names.

```
Google Drive ──► connectors/drive.py ──► processing/document_processor.py ──► embedding/embedder.py ──► search/vector_store.py
   (list + download,           (extract PDF/Docs/TXT, clean,          (all-MiniLM-L6-v2,          (FAISS IndexFlatIP +
    incremental)                tables→rows, structure-aware chunks)    batched, normalised)        chunk text + metadata, persisted)
                                                                                                          │
POST /ask ──► embed query ──► top-k search (+ metadata filters) ──► sanitize ──► LLM (grounded prompt) ──► {answer, sources}
```

## Project layout

| Path | Responsibility |
|---|---|
| `app/connectors/drive.py` | Google Drive auth (service account or OAuth), recursive folder listing, download/export. Also has a local-folder connector with the same interface, for offline tests. |
| `app/processing/document_processor.py` | Text extraction (PyMuPDF, python-docx), cleaning, chunking, metadata |
| `app/embedding/embedder.py` | SentenceTransformers batch embeddings and a cached query embedding |
| `app/search/vector_store.py` | FAISS index, chunk/metadata store, filters, atomic persistence |
| `app/pipeline.py` | Incremental sync: add, update, rename, delete and dedupe |
| `app/rag.py` | Retrieval, prompt-injection filter, LLM call, citations → sources, answer cache |
| `app/api/routes.py` | `POST /sync-drive`, `POST /ask`, `GET /documents`, `GET /health` |
| `static/index.html` | Web UI (served at `/`): sync, chat, sources, folder filter |
| `tests/` | Pipeline and API tests (fake Drive, fake LLM, real embeddings and FAISS) |
| `sample_data/` | Nimbus Retail sample docs (fictional), including edge cases |

## Setup

### 1. Install

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. LLM

The default is a free local model through [Ollama](https://ollama.com):

```bash
ollama pull llama3.2:3b && ollama serve
```

To use OpenAI instead, set `OPENAI_BASE_URL=` (empty), `OPENAI_API_KEY=sk-...` and `LLM_MODEL=gpt-4o-mini` in `.env`. Any OpenAI-compatible endpoint works.

### 3. Google Drive credentials (service account, recommended)

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project, then go to **APIs & Services → Library** and enable **Google Drive API**.
2. Go to **IAM & Admin → Service Accounts**, create a service account, then under **Keys → Add key → JSON**, download the key.
3. Save the key as `credentials/service_account.json`. It is gitignored, so it never gets committed.
4. In Google Drive, open the folder you want to sync. **Share** it with the service account's email (`...@...iam.gserviceaccount.com`) as **Viewer**.
5. Copy the folder ID from its URL (`https://drive.google.com/drive/folders/<FOLDER_ID>`) into `.env` as `DRIVE_FOLDER_ID`.

**OAuth alternative:** create an OAuth client of type **Desktop app**, save it as `credentials/client_secret.json`, and set `DRIVE_AUTH=oauth` and `GOOGLE_CREDENTIALS_FILE=credentials/client_secret.json`. The first sync opens a browser for consent, and the token is cached in `credentials/token.json`.

**No Drive yet?** Set `DRIVE_AUTH=local` to sync `sample_data/drive_upload/` from disk through the same pipeline.

### 4. Run

```bash
uvicorn app.main:app --port 8000
```

Interactive docs are served at http://localhost:8000/docs.

### 5. Sync and ask

```bash
curl -X POST localhost:8000/sync-drive
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' -d '{"query": "What is our refund policy?"}'
```

### Docker (bonus)

```bash
docker build -t highwatch-rag .
docker run -p 8000:8000 --env-file .env \
  -e OPENAI_BASE_URL=http://host.docker.internal:11434/v1 \
  -v "$PWD/credentials:/app/credentials" -v "$PWD/data:/app/data" highwatch-rag
```

### Tests

```bash
pytest -q
```

The tests cover incremental edit/rename/delete, dedupe, corrupt/locked/scanned/empty files, filters, cache, prompt injection and the API contract.

## API

### `POST /sync-drive`
This endpoint fetches the folder recursively and re-indexes only new or changed files. Add `?background=true` to get a `job_id` immediately and poll `GET /sync-drive/{job_id}`. A second sync while one is running returns `409`. Drive auth or API failures return `502` with the reason.

```json
{
  "added":   [{"file": "Policies/Refund_Policy.pdf", "chunks": 1}, ...],
  "updated": [], "renamed": [], "deleted": [], "unchanged": 0,
  "skipped": [
    {"file": "Restricted/", "reason": "folder excluded by DRIVE_EXCLUDE_FOLDERS"},
    {"file": "Edge_Cases/Board_Minutes_Locked.pdf", "reason": "PDF is password-protected"},
    {"file": "Edge_Cases/Corrupt_Report.pdf", "reason": "could not open PDF (file is corrupt or not a PDF)"},
    {"file": "Edge_Cases/Vendor_Agreement_Scanned.pdf", "reason": "no extractable text (scanned image PDF? OCR is not enabled)"},
    {"file": "Edge_Cases/Office_Photo.png", "reason": "unsupported type image/png"}
  ],
  "documents": 8, "chunks": 41, "duration_s": 2.4
}
```

### `POST /ask`
```json
{"query": "What is the hotel limit for grade G7 in a Tier 2 city?",
 "top_k": 5,
 "filters": {"folder": "Policies"}}
```
Only `query` is required. `filters` does an exact match on `folder`, `file_name`, `doc_id` or `mime_type`.

```json
{
  "answer": "The hotel limit for grade G7 in a Tier 2 city is INR 6400. [1]",
  "sources": ["Travel_Expense_Policy.pdf"],
  "citations": [{"n": 1, "file_name": "Travel_Expense_Policy.pdf", "folder": "Policies", "doc_id": "...", "score": 0.61, "text": "..."}],
  "cached": false
}
```
When the documents don't contain the answer, the response is `{"answer": "I couldn't find this information in the available documents.", "sources": []}`.

Errors: `409` means nothing is indexed yet; `422` means a bad request body; `503` means the LLM is unreachable.

### `GET /documents`, `GET /health`
These return what is indexed, and the service status.

All 11 sample questions, with real outputs from a Google Drive run, are in **[docs/sample_outputs.md](docs/sample_outputs.md)**. The full real-Drive test is in **[docs/drive_sync_log.md](docs/drive_sync_log.md)**: first sync, an unchanged re-sync, then rename, trash and new-version changes.

## Design decisions

**Chunking.** Extraction keeps document structure as blocks: headings, paragraphs, list items and table rows.
- Blocks are packed whole into chunks of up to 180 words (`CHUNK_WORDS`). A block is only split, by sentence, if it is longer than that on its own.
- Small sections share a chunk, so a one-page policy stays in one piece. When a chunk fills up, the next one starts with the current section heading plus about 40 words of overlap.
- Table rows are written out with their column headers, for example `Grade and city tier: G7, Tier 2; Hotel (INR): 6400`. A row retrieved on its own is still meaningful.
- Running headers and footers, which repeat on most pages, and bare page numbers are removed.

**Metadata.** Every chunk stores `doc_id`, `file_name` and `source: "gdrive"`, plus `folder`, `mime_type` and `chunk_index`. The file name is also embedded with the chunk text, which helps match "refund policy" to `Refund_Policy.pdf`.

**Retrieval.**
- Embeddings are normalised, and the index is a FAISS `IndexFlatIP`, so scores are exact cosine similarity. At this scale exact search is fast, and nothing needs training.
- Chunks below `MIN_SCORE` are not treated as evidence. If nothing passes, the API refuses without calling the LLM.
- Metadata filters use FAISS `IDSelectorBatch`, so they are applied inside the search rather than by over-fetching.

**Grounding.**
- The prompt allows only facts from the numbered excerpts, requires `[n]` citations, and fixes the exact "couldn't find" reply.
- `sources` is built from the excerpts the model actually cited.
- Document lines that look like instructions to an AI (prompt injection, such as the sample `Supplier_Email.txt`) are replaced before they reach the LLM.

**Incremental sync.** Per-file state is kept: Drive id, checksum (`md5Checksum`, or `modifiedTime` for Google Docs) and a SHA-256 of the content.

| Case | What happens |
|---|---|
| Unchanged | Skipped without downloading |
| Renamed or moved (same id, same bytes) | Metadata is updated in place, with no re-embedding |
| Edited (for example a new version uploaded with "Manage versions") | Old chunks are removed and the file is re-indexed |
| Deleted, trashed or moved out of the folder | Removed from the index |
| Exact duplicate content | Skipped with "duplicate of …" |

**Access control.** `DRIVE_EXCLUDE_FOLDERS` (default `Restricted,Archive`) keeps confidential and outdated folders out of the index entirely. That's why "What is the CEO's salary?" is refused. It's a simple stand-in for per-user permissions.

**Storage.**
- FAISS index plus `store.json` (chunk text and metadata), written atomically to `DATA_DIR`. They survive restarts.
- Raw downloads are kept in `data/raw/`.

**Caching.** Query embeddings are cached in an LRU. Answers are cached by query, filters and index version, so any sync invalidates them automatically.

**Async.** `POST /sync-drive?background=true` runs the pipeline in a background thread with job-status polling. Blocking work runs in FastAPI's threadpool.

**Why FAISS and not OpenSearch.** FAISS needs no extra service to run, and this corpus fits easily in memory. The store's interface (`upsert_doc`, `remove_doc`, `search(filters)`) maps one-to-one onto an OpenSearch k-NN index if the corpus grows.

## Limitations

- Scanned PDFs are reported as skipped; OCR is not included.
- Excluding folders is all or nothing; there is no per-user ACL.
- A 3B local model is less precise than GPT-class models. Switch `LLM_MODEL` to use a stronger one.
