"""Turn raw file bytes into clean, metadata-tagged chunks.

Pipeline: extract blocks (paragraphs, headings, table rows) -> clean -> chunk by structure.
Tables are flattened row by row with their column headers ("Hotel (INR): 5000"), so a single row
still makes sense when it is retrieved on its own.
"""
import io
import re
import unicodedata
from collections import Counter

from app import config
from app.connectors.drive import DOCX, GDOC, PDF, TXT


class ExtractionError(Exception):
    """The file cannot be turned into text; the message says why (shown in the sync report)."""


# ---------- extraction ----------

def _row_text(headers: list[str], cells: list[str]) -> str:
    if headers and len(headers) == len(cells) and headers != cells:
        return "; ".join(f"{h}: {c}" for h, c in zip(headers, cells) if c)
    return " | ".join(c for c in cells if c)


def _table_rows(rows: list[list[str]]) -> list[str]:
    rows = [[(c or "").strip() for c in r] for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        return []
    headers = rows[0]
    return [_row_text(headers, r) for r in rows[1:]] or [" | ".join(headers)]


def _pdf_blocks(data: bytes) -> list[str]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:
        raise ExtractionError("could not open PDF (file is corrupt or not a PDF)") from e
    if doc.needs_pass and not doc.authenticate(""):
        raise ExtractionError("PDF is password-protected")
    pages = []
    for page in doc:
        items = []  # (y, text) so tables stay in reading order
        tables = page.find_tables().tables
        boxes = [pymupdf.Rect(t.bbox) for t in tables]
        for t, box in zip(tables, boxes):
            items += [(box.y0 + i * 1e-3, row) for i, row in enumerate(_table_rows(t.extract()))]
        for x0, y0, x1, y1, text, *_ in page.get_text("blocks", sort=True):
            if not any(pymupdf.Rect(x0, y0, x1, y1).intersects(b) for b in boxes):
                items.append((y0, text))
        pages.append([text for _, text in sorted(items, key=lambda i: i[0])])
    # Lines that repeat on most pages are running headers/footers, not content.
    if len(pages) > 2:
        counts = Counter(b.strip() for p in pages for b in set(p))
        repeated = {b for b, n in counts.items() if n >= 0.6 * len(pages)}
        pages = [[b for b in p if b.strip() not in repeated] for p in pages]
    return [b.replace("\n", " ") for p in pages for b in p]  # inside a text block, newlines are just wrapping


def _docx_blocks(data: bytes) -> list[str]:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        d = docx.Document(io.BytesIO(data))
    except Exception as e:
        raise ExtractionError("could not open Word document") from e
    blocks = []
    for el in d.element.body.iterchildren():  # body order keeps tables between the right paragraphs
        if el.tag.endswith("}p"):
            blocks.append(Paragraph(el, d).text)
        elif el.tag.endswith("}tbl"):
            blocks += _table_rows([[c.text for c in r.cells] for r in Table(el, d).rows])
    return blocks


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")  # never fails


def extract_blocks(data: bytes, mime_type: str) -> list[str]:
    if mime_type == PDF:
        return _pdf_blocks(data)
    if mime_type in (DOCX, GDOC):  # Google Docs are exported as .docx so tables survive
        return _docx_blocks(data)
    if mime_type == TXT:
        return _decode(data).splitlines()
    raise ExtractionError(f"unsupported type {mime_type}")


# ---------- cleaning ----------

_PAGE_NO = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$", re.I)


def clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return text.strip()


def clean_blocks(blocks: list[str]) -> list[str]:
    out = []
    for b in blocks:
        b = clean(b)
        if b and not _PAGE_NO.match(b):
            out.append(b)
    return out


# ---------- chunking ----------

def _is_heading(block: str) -> bool:
    # "Chief Executive: INR 1,20,00,000" is a fact, not a heading.
    return (len(block.split()) <= 8 and not block.endswith((".", ":", ";", ","))
            and " | " not in block and "; " not in block and not re.search(r":.*\d", block))


def _sentences(block: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", block)


def chunk_blocks(blocks: list[str], max_words: int = config.CHUNK_WORDS, overlap: int = config.CHUNK_OVERLAP) -> list[str]:
    """Pack whole blocks (headings, paragraphs, list items, table rows) into chunks of up to max_words.

    Small sections share a chunk, so a short policy stays whole. A block is never cut mid-way unless it
    alone exceeds max_words (then it is split by sentence). When a chunk fills up, the next one starts
    with the current section heading plus ~overlap words of trailing context.
    """
    def words(lines):
        return sum(len(x.split()) for x in lines)

    chunks, cur, heading, prev_heading = [], [], "", False
    for b in blocks:
        is_h = _is_heading(b)
        for piece in ([b] if is_h or len(b.split()) <= max_words else _sentences(b)):
            if cur and words(cur) + len(piece.split()) > max_words:
                chunks.append("\n".join(cur))
                tail = []
                for x in reversed(cur):
                    if x == heading or words(tail) + len(x.split()) > overlap:
                        break
                    tail.insert(0, x)
                cur = ([heading] if heading and not is_h else []) + tail
            cur.append(piece)
        if is_h:
            # Stacked headings ("SOP-SEC-014: Laptop loss" then "Version 3.1") read as one heading.
            heading = f"{heading} - {b}" if prev_heading and heading else b
        prev_heading = is_h
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def process(file: dict, data: bytes) -> tuple[str, list[dict]]:
    """Return (full clean text, chunks). Each chunk carries the metadata required by the assignment."""
    blocks = clean_blocks(extract_blocks(data, file["mime_type"]))
    text = "\n".join(blocks)
    if not text:
        raise ExtractionError("no extractable text" + (" (scanned image PDF? OCR is not enabled)" if file["mime_type"] == PDF else " (file is empty)"))
    chunks = [
        {"chunk_text": c, "doc_id": file["id"], "file_name": file["name"], "source": "gdrive",
         "folder": file.get("path", ""), "mime_type": file["mime_type"], "chunk_index": i}
        for i, c in enumerate(chunk_blocks(blocks))
    ]
    return text, chunks
