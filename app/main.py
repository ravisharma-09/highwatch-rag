from fastapi import FastAPI

from app.api.routes import router

app = FastAPI(
    title="Highwatch RAG - Google Drive Q&A",
    description="Sync documents from Google Drive, then ask questions answered from them with sources.",
    version="1.0.0",
)
app.include_router(router)
