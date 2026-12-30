"""All settings come from environment variables (see .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


# Google Drive
DRIVE_AUTH = os.getenv("DRIVE_AUTH", "service_account")  # service_account | oauth | local
GOOGLE_CREDENTIALS_FILE = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials/service_account.json")
GOOGLE_TOKEN_FILE = os.getenv("GOOGLE_TOKEN_FILE", "credentials/token.json")
DRIVE_FOLDER_ID = os.getenv("DRIVE_FOLDER_ID", "")  # root folder to sync; empty = everything visible
DRIVE_EXCLUDE_FOLDERS = _list("DRIVE_EXCLUDE_FOLDERS", "Restricted,Archive")
LOCAL_DOCS_DIR = os.getenv("LOCAL_DOCS_DIR", "sample_docs")  # used only when DRIVE_AUTH=local

# Storage
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))

# Chunking
CHUNK_WORDS = int(os.getenv("CHUNK_WORDS", "180"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "40"))

# Embeddings
EMBED_MODEL = os.getenv("EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBED_BATCH = int(os.getenv("EMBED_BATCH", "32"))

# Retrieval
TOP_K = int(os.getenv("TOP_K", "5"))
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.30"))  # below this cosine score, a chunk is not evidence

# LLM: any OpenAI-compatible API. Default is local Ollama; set OPENAI_BASE_URL empty + OPENAI_API_KEY for OpenAI.
LLM_BASE_URL = os.getenv("OPENAI_BASE_URL", "http://localhost:11434/v1") or None
LLM_API_KEY = os.getenv("OPENAI_API_KEY", "ollama")
LLM_MODEL = os.getenv("LLM_MODEL", "llama3.2:3b")
