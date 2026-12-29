"""PDF text, reading scanned pages with a local vision model."""
import asyncio, base64, io
import httpx
import pymupdf
from pypdf import PdfReader
from app.config import OLLAMA_BASE_URL

MAX_PAGES = 10


def read_pdf(data: bytes) -> str:
    text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    if text.strip():
        return text
    from app.attachments import vision_model
    model = asyncio.run(vision_model("gemma4:12b"))
    doc, out = pymupdf.open(stream=data, filetype="pdf"), []
    for page in list(doc)[:MAX_PAGES]:
        image = base64.b64encode(page.get_pixmap(dpi=120).tobytes("png")).decode()
        r = httpx.post(f"{OLLAMA_BASE_URL}/api/generate", timeout=600, json={
            "model": model, "stream": False, "images": [image],
            "prompt": "Transcribe all text on this page. Output only the text."})
        r.raise_for_status()
        out.append(r.json()["response"])
    if len(doc) > MAX_PAGES:
        out.append(f"[Only the first {MAX_PAGES} of {len(doc)} scanned pages were read.]")
    return "\n\n".join(out)
