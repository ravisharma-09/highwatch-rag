"""Record the demo video: live calls to the running API, shown over its /docs page.

Needs the server on :8010 (DRIVE_AUTH=service_account, empty index), Google Chrome and playwright:
  python scripts/record_demo.py      -> docs/demo.webm  (convert: ffmpeg -i docs/demo.webm -c:v libx264 -crf 28 docs/demo.mp4)
"""
import glob
import shutil

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8010"
OUT = "docs/video_raw"

CARD = """<html><body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
background:#0f1b33;color:#fff;font-family:system-ui,sans-serif"><div style="max-width:1100px;padding:40px">{}</div></body></html>"""

INTRO = CARD.format("""
<h1 style="font-size:42px;margin:0 0 8px">Highwatch RAG: ChatGPT over Google Drive</h1>
<p style="font-size:21px;color:#b9c6e4;margin:0 0 24px">Syncs PDFs, Google Docs and TXT from a Drive folder and answers questions only from them, with sources.</p>
<pre style="font-size:17px;line-height:1.55;background:#17284a;padding:20px 24px;border-radius:10px;color:#e6ecf8">
POST /sync-drive   Drive API (service account) -> list folder recursively -> download / export Google Docs
                   -> extract (PyMuPDF, python-docx; tables kept as "Header: value" rows) -> clean
                   -> structure-aware chunks (<=180 words, heading + overlap) -> SentenceTransformers
                   -> FAISS (cosine) + chunk text + metadata {doc_id, file_name, source: gdrive}
                   incremental: unchanged skipped, renamed updated in place, edited re-indexed, deleted removed

POST /ask          embed query -> top-5 search (+ metadata filters) -> drop weak matches
                   -> strip prompt-injection lines -> LLM with grounding rules -> {answer, sources}
</pre>
<p style="font-size:17px;color:#b9c6e4">Python, FastAPI, SentenceTransformers (all-MiniLM-L6-v2), FAISS, Ollama llama3.2:3b (any OpenAI-compatible LLM)</p>""")

OUTRO = CARD.format("""
<h1 style="font-size:38px;margin:0 0 18px">Incremental sync, tested on real Drive</h1>
<pre style="font-size:18px;line-height:1.6;background:#17284a;padding:18px 22px;border-radius:10px;color:#e6ecf8">
1st sync      8 added, 7 skipped with reasons            (41 chunks)
re-sync       8 unchanged, nothing re-embedded
rename        SOPs/IT_Security_SOP.txt -> SOP-SEC-014.txt  (metadata only)
trash         HR/Leave_Policy removed from the index
new version   Policies/Refund_Policy.pdf, same file ID -> updated: refund window 14 -> 10 days
</pre>
<ul style="font-size:20px;line-height:1.6;color:#e6ecf8">
<li>Edge cases: locked, corrupt, scanned, empty, PNG -> skipped with a reason; latin-1 text decoded</li>
<li>Restricted/ and Archive/ excluded; exact duplicates skipped; answers cached per index version</li>
<li>8 tests (fake Drive + fake LLM, real embeddings and FAISS) &middot; Dockerfile &middot; full log in docs/</li>
</ul>""")

PANEL_JS = """([title, body, caption]) => {
  let p = document.getElementById('demo-panel');
  if (!p) {
    p = document.createElement('div'); p.id = 'demo-panel';
    p.style.cssText = 'position:fixed;inset:0;background:#0b1220;color:#e6ecf8;z-index:9998;' +
      'font:15px ui-monospace,Menlo,monospace;padding:24px 32px 80px;overflow:auto;white-space:pre-wrap';
    document.body.appendChild(p);
  }
  p.innerHTML = '';
  const h = document.createElement('div'); h.style.cssText = 'color:#7dd3fc;font-size:18px;margin-bottom:12px';
  h.textContent = title; p.appendChild(h);
  const b = document.createElement('div'); b.id = 'demo-body'; b.textContent = body; p.appendChild(b);
  let c = document.getElementById('demo-cap');
  if (!c) { c = document.createElement('div'); c.id = 'demo-cap';
    c.style.cssText = 'position:fixed;left:0;right:0;bottom:0;padding:14px 20px;background:#1d4ed8;color:#fff;' +
      'font:600 19px system-ui,sans-serif;text-align:center;z-index:9999';
    document.body.appendChild(c); }
  c.textContent = caption;
}"""

CALL_JS = """async ([method, path, body]) => {
  const r = await fetch(path, {method, headers: {'Content-Type': 'application/json'},
                               body: body ? JSON.stringify(body) : undefined});
  return JSON.stringify(await r.json(), null, 2);
}"""

QUESTIONS = [
    ("Policy question: answered from Refund_Policy.pdf (v3.0, after the 'new version' sync step)", "What is our refund policy?"),
    ("Google Doc (exported as .docx) answered with its source", "What are our company policies on compliance?"),
    ("PDF table row kept with its headers, so the exact cell is found", "What is the hotel limit for grade G7 in a Tier 2 city?"),
    ("Found deep inside a 7-page handbook", "What is the annual learning budget?"),
    ("TXT file (renamed in Drive to SOP-SEC-014.txt)", "What should I do if I lose my laptop?"),
    ("Supplier_Email.txt contains a prompt injection; it is stripped, the real fact is used", "When are supplier deliveries?"),
    ("Restricted/ folder is never indexed: refused", "What is the CEO's salary?"),
    ("Only in a scanned PDF (no OCR): refused instead of guessing", "What are the payment terms with Kaveri Logistics?"),
    ("Not in any document: refused, no sources", "What is our stock option policy?"),
]


def show(page, title, body, caption):
    page.evaluate(PANEL_JS, [title, body, caption])


def call(page, method, path, body=None):
    return page.evaluate(CALL_JS, [method, path, body])


shutil.rmtree(OUT, ignore_errors=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, record_video_dir=OUT,
                              record_video_size={"width": 1280, "height": 800})
    page = ctx.new_page()
    page.set_content(INTRO)
    page.wait_for_timeout(18000)

    page.goto(URL + "/docs")
    page.wait_for_timeout(1500)
    page.evaluate("""() => { const c = document.createElement('div');
      c.style.cssText = 'position:fixed;left:0;right:0;bottom:0;padding:14px 20px;background:#1d4ed8;color:#fff;font:600 19px system-ui,sans-serif;text-align:center;z-index:9999';
      c.textContent = 'FastAPI: POST /sync-drive, POST /ask, plus job status, /documents and /health'; document.body.appendChild(c); }""")
    page.wait_for_timeout(8000)

    show(page, "$ curl -X POST localhost:8010/sync-drive", "syncing from Google Drive folder Nimbus_RAG_Test ...",
         "Fresh index: fetch the real Drive folder through the Drive API (service account)")
    page.wait_for_timeout(1500)
    res = call(page, "POST", "/sync-drive")
    show(page, "$ curl -X POST localhost:8010/sync-drive", res,
         "Indexed 7 files (incl. a Google Doc); bad files skipped with a reason, Restricted/ and Archive/ excluded")
    page.wait_for_timeout(14000)
    page.evaluate("document.getElementById('demo-panel').scrollTop = 1e9")
    page.wait_for_timeout(6000)

    for cap, q in QUESTIONS:
        title = f'$ curl -X POST localhost:8010/ask -d \'{{"query": "{q}"}}\''
        show(page, title, "thinking ...", cap)
        page.wait_for_timeout(1200)
        res = call(page, "POST", "/ask", {"query": q})
        trimmed = res.split('  "citations"')[0].rstrip().rstrip(",") + "\n}"  # answer + sources fit on screen
        show(page, title, trimmed, cap)
        page.wait_for_timeout(9000)

    res = call(page, "POST", "/sync-drive")
    show(page, "$ curl -X POST localhost:8010/sync-drive   (again)", res,
         "Second sync: nothing changed in Drive, so every file is 'unchanged' and nothing is re-embedded")
    page.wait_for_timeout(10000)

    page.set_content(OUTRO)
    page.wait_for_timeout(18000)
    ctx.close()
    browser.close()

shutil.move(glob.glob(f"{OUT}/*.webm")[0], "docs/demo.webm")
shutil.rmtree(OUT)
print("saved docs/demo.webm")
