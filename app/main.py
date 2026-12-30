from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app.api.routes import router

app = FastAPI(
    title="Highwatch RAG - Google Drive Q&A",
    description="Sync documents from Google Drive, then ask questions answered from them with sources.",
    version="1.0.0",
)
app.include_router(router)
INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"


@app.get("/", include_in_schema=False)
def ui():
    return FileResponse(INDEX)
