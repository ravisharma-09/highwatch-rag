"""Google Drive connector: authenticate, list supported files under a folder (recursively), download them.

Every file is returned as a plain dict:
  {id, name, mime_type, path, modified, checksum}
`path` is the folder path inside the synced root, e.g. "Policies".
"""
import hashlib
import io
import mimetypes
import os
from pathlib import Path

from app import config

PDF = "application/pdf"
TXT = "text/plain"
GDOC = "application/vnd.google-apps.document"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FOLDER = "application/vnd.google-apps.folder"
SUPPORTED = {PDF, TXT, GDOC, DOCX}
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


class DriveError(Exception):
    """Drive could not be reached or refused the request; the message is safe to show to API users."""


class GoogleDriveConnector:
    def __init__(self, auth: str = config.DRIVE_AUTH, folder_id: str = config.DRIVE_FOLDER_ID):
        if not folder_id:
            raise DriveError("DRIVE_FOLDER_ID is not set. Put the ID of the Drive folder to sync in .env.")
        self.folder_id = folder_id
        self.service = self._build_service(auth)

    @staticmethod
    def _build_service(auth: str):
        from googleapiclient.discovery import build

        creds_file = config.GOOGLE_CREDENTIALS_FILE
        if not os.path.exists(creds_file):
            raise DriveError(f"Google credentials file not found: {creds_file}. See README > Google Drive setup.")
        if auth == "service_account":
            from google.oauth2 import service_account

            creds = service_account.Credentials.from_service_account_file(creds_file, scopes=SCOPES)
        elif auth == "oauth":
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow

            token = config.GOOGLE_TOKEN_FILE
            creds = Credentials.from_authorized_user_file(token, SCOPES) if os.path.exists(token) else None
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            if not creds or not creds.valid:
                # First run opens a browser for consent, then the token is cached for later runs.
                creds = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES).run_local_server(port=0)
                Path(token).write_text(creds.to_json())
        else:
            raise DriveError(f"Unknown DRIVE_AUTH '{auth}'. Use service_account, oauth or local.")
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    def _children(self, folder_id: str) -> list[dict]:
        from googleapiclient.errors import HttpError

        items, page = [], None
        fields = "nextPageToken, files(id, name, mimeType, modifiedTime, md5Checksum)"
        try:
            while True:
                resp = self.service.files().list(
                    q=f"'{folder_id}' in parents and trashed = false",
                    fields=fields, pageSize=1000, pageToken=page,
                    supportsAllDrives=True, includeItemsFromAllDrives=True,
                ).execute()
                items += resp.get("files", [])
                page = resp.get("nextPageToken")
                if not page:
                    return items
        except HttpError as e:
            raise DriveError(f"Drive API error while listing folder {folder_id}: {e.status_code} {e.reason}") from e

    def list_files(self) -> tuple[list[dict], list[dict]]:
        """Return (supported files, skipped files with reasons). Walks subfolders breadth-first."""
        files, skipped, queue = [], [], [(self.folder_id, "")]
        while queue:
            fid, path = queue.pop(0)
            for f in self._children(fid):
                if f["mimeType"] == FOLDER:
                    if f["name"] in config.DRIVE_EXCLUDE_FOLDERS:
                        skipped.append({"file": f"{path}/{f['name']}/".lstrip("/"), "reason": "folder excluded by DRIVE_EXCLUDE_FOLDERS"})
                    else:
                        queue.append((f["id"], f"{path}/{f['name']}".lstrip("/")))
                elif f["mimeType"] in SUPPORTED:
                    files.append({
                        "id": f["id"], "name": f["name"], "mime_type": f["mimeType"], "path": path,
                        "modified": f.get("modifiedTime", ""),
                        "checksum": f.get("md5Checksum") or f.get("modifiedTime", ""),
                    })
                else:
                    skipped.append({"file": f"{path}/{f['name']}".lstrip("/"), "reason": f"unsupported type {f['mimeType']}"})
        return files, skipped

    def download(self, file: dict) -> bytes:
        """Binary content of a file. Google Docs are exported as .docx so their tables survive."""
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaIoBaseDownload

        try:
            if file["mime_type"] == GDOC:
                request = self.service.files().export_media(fileId=file["id"], mimeType=DOCX)
            else:
                request = self.service.files().get_media(fileId=file["id"], supportsAllDrives=True)
            buf, done = io.BytesIO(), False
            downloader = MediaIoBaseDownload(buf, request)
            while not done:
                _, done = downloader.next_chunk()
            return buf.getvalue()
        except HttpError as e:
            raise DriveError(f"Drive API error downloading {file['name']}: {e.status_code} {e.reason}") from e


class LocalFolderConnector:
    """Same interface, reading a local folder. Used for tests and offline demos (DRIVE_AUTH=local).

    shortcut: file id is a hash of the relative path, so a local rename looks like delete + add; real Drive keeps ids.
    """

    def __init__(self, root: str = config.LOCAL_DOCS_DIR):
        self.root = Path(root)
        if not self.root.is_dir():
            raise DriveError(f"Local docs folder not found: {root}")

    def list_files(self) -> tuple[list[dict], list[dict]]:
        files, skipped = [], []
        for p in sorted(self.root.rglob("*")):
            rel = p.relative_to(self.root)
            if not p.is_file() or p.name.startswith("."):
                continue
            if any(part in config.DRIVE_EXCLUDE_FOLDERS for part in rel.parts[:-1]):
                skipped.append({"file": str(rel), "reason": "folder excluded by DRIVE_EXCLUDE_FOLDERS"})
                continue
            mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if mime not in SUPPORTED:
                skipped.append({"file": str(rel), "reason": f"unsupported type {mime}"})
                continue
            st = p.stat()
            files.append({
                "id": hashlib.sha1(str(rel).encode()).hexdigest()[:16], "name": p.name, "mime_type": mime,
                "path": str(rel.parent) if str(rel.parent) != "." else "",
                "modified": str(st.st_mtime), "checksum": f"{st.st_mtime}-{st.st_size}",
            })
        return files, skipped

    def download(self, file: dict) -> bytes:
        return (self.root / file["path"] / file["name"]).read_bytes()


def get_connector():
    return LocalFolderConnector() if config.DRIVE_AUTH == "local" else GoogleDriveConnector()
