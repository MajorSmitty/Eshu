"""User-owned reference-file library for the Unified Knowledge Engine.

Original uploads are parsed and their extracted text is retained in SQLite. The
binary source file is not retained; this keeps retrieval, export and deletion
contained in Eshu's existing per-user data lifecycle.
"""
from __future__ import annotations

import hashlib
import io
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.auth import require_user
from app.db import get_conn
from app.features import read_upload, check_upload_size
from app.config import MAX_UPLOAD_BYTES

router = APIRouter(prefix="/api/library/files")
MAX_FILES_PER_USER = 100
MAX_FILE_TEXT_CHARS = 8_000_000
MAX_TOTAL_TEXT_CHARS = 80_000_000
MAX_LIBRARY_UPLOAD_BYTES = min(MAX_UPLOAD_BYTES, 100 * 1024 * 1024)
MAX_LIBRARY_ZIP_UPLOAD_BYTES = min(MAX_UPLOAD_BYTES, 250 * 1024 * 1024)
MAX_ARCHIVE_UNCOMPRESSED = 512 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 25_000
PREVIEW_CHARS = 16_000
ALLOWED = {".pdf", ".docx", ".epub", ".zip", ".txt", ".md", ".csv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml", ".log"}


def init_library() -> None:
    with get_conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS library_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            extension TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            size_bytes INTEGER NOT NULL DEFAULT 0,
            characters INTEGER NOT NULL DEFAULT 0,
            word_count INTEGER NOT NULL DEFAULT 0,
            page_count INTEGER,
            extraction_note TEXT NOT NULL DEFAULT '',
            knowledge_enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, content_hash)
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_library_files_user ON library_files(user_id, knowledge_enabled, id)")
        c.execute("""CREATE TABLE IF NOT EXISTS library_collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL COLLATE NOCASE,
            knowledge_enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, name)
        )""")
        file_columns = {row[1] for row in c.execute("PRAGMA table_info(library_files)")}
        if "collection_id" not in file_columns:
            c.execute("ALTER TABLE library_files ADD COLUMN collection_id INTEGER")
        c.execute("CREATE INDEX IF NOT EXISTS idx_library_files_collection ON library_files(user_id, collection_id, knowledge_enabled, id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_library_collections_user ON library_collections(user_id, name)")


class _TextHTML(HTMLParser):
    BLOCKED = {"script", "style", "svg", "noscript"}
    BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.blocked = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKED:
            self.blocked += 1
        elif not self.blocked and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCKED and self.blocked:
            self.blocked -= 1
        elif not self.blocked and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.blocked and data.strip():
            self.parts.append(data.strip())


def _html_to_text(raw: bytes) -> str:
    parser = _TextHTML()
    parser.feed(raw.decode("utf-8", errors="replace"))
    return "\n".join(part for part in parser.parts if part).strip()


def _safe_archive(z: zipfile.ZipFile) -> None:
    infos = z.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise HTTPException(413, "That document contains too many internal files")
    expanded = sum(i.file_size for i in infos)
    if expanded > MAX_ARCHIVE_UNCOMPRESSED:
        raise HTTPException(413, "That document expands beyond the safe extraction limit")
    if any(i.file_size > 100 * 1024 * 1024 for i in infos):
        raise HTTPException(413, "That document contains an unusually large internal file")


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _safe_archive(z)
            if "word/document.xml" not in z.namelist():
                raise ValueError("Not a Word document")
        from docx import Document
        document = Document(io.BytesIO(data))
        parts = [p.text.strip() for p in document.paragraphs if p.text.strip()]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " / ") for cell in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n\n".join(parts)
    except HTTPException:
        raise
    except Exception as exc:
        raise ValueError("Could not read this Word document. Try saving it as .docx.") from exc


def _extract_epub(data: bytes) -> tuple[str, int | None]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _safe_archive(z)
            names = set(z.namelist())
            if "META-INF/container.xml" not in names:
                raise ValueError("EPUB package metadata is missing")
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = next((el.attrib.get("full-path") for el in container.iter() if el.tag.endswith("rootfile")), None)
            if not rootfile or rootfile not in names:
                raise ValueError("EPUB book package could not be found")
            package = ET.fromstring(z.read(rootfile))
            manifest: dict[str, str] = {}
            for item in package.iter():
                if item.tag.endswith("item"):
                    item_id, href = item.attrib.get("id"), item.attrib.get("href")
                    media = item.attrib.get("media-type", "")
                    if item_id and href and ("xhtml" in media or "html" in media or href.lower().endswith((".xhtml", ".html", ".htm"))):
                        base = posixpath.dirname(rootfile)
                        path = posixpath.normpath(posixpath.join(base, unquote(urlsplit(href).path)))
                        if path in names:
                            manifest[item_id] = path
            spine_ids = [el.attrib.get("idref") for el in package.iter() if el.tag.endswith("itemref")]
            ordered = [manifest[i] for i in spine_ids if i in manifest]
            if not ordered:
                ordered = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
            title = next(((el.text or "").strip() for el in package.iter() if el.tag.endswith("title") and (el.text or "").strip()), "")
            chapters = [_html_to_text(z.read(path)) for path in ordered]
            chapters = [text for text in chapters if text]
            result = (f"{title}\n\n" if title else "") + "\n\n".join(chapters)
            return result, len(chapters)
    except HTTPException:
        raise
    except Exception as exc:
        raise ValueError("Could not read this EPUB. Check that it is a valid, unprotected EPUB book.") from exc


def _extract(data, filename: str) -> tuple[str, int | None, str]:
    ext = Path(filename).suffix.lower()
    note = ""
    pages: int | None = None
    if ext == ".zip":
        from app.zipcode import read_zip
        text = read_zip(data)
        note = "Indexed source files from this ZIP without extracting or executing repository files. Eshu selects relevant files for each question."
    elif ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception:
                    raise ValueError("This PDF is password-protected")
            pages = len(reader.pages)
            page_parts = []
            for number, page in enumerate(reader.pages, 1):
                content = (page.extract_text() or "").strip()
                if content:
                    page_parts.append(f"[Page {number}]\n{content}")
            text = "\n\n".join(page_parts)
            if not text:
                from app.ocr import read_pdf
                text = read_pdf(data)
                if pages and pages > 10:
                    note = "This is a scanned PDF. OCR read up to 10 pages; text-based PDFs are extracted across all pages."
                else:
                    note = "Text was recovered using OCR because the PDF did not contain a selectable text layer."
        except HTTPException:
            raise
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Could not read this PDF. It may be damaged or password-protected.") from exc
    elif ext == ".docx":
        text = _extract_docx(data)
    elif ext == ".epub":
        text, pages = _extract_epub(data)
        if pages:
            note = f"Extracted text from {pages} readable chapters/sections."
    elif ext in {".html", ".htm"}:
        text = _html_to_text(data)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        if "\x00" in text[:4096]:
            raise ValueError("This looks like a binary document. For Word files, upload .docx rather than legacy .doc.")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ValueError("No readable text was found in this file")
    if len(text) > MAX_FILE_TEXT_CHARS:
        text = text[:MAX_FILE_TEXT_CHARS].rstrip()
        note = (note + " " if note else "") + f"Extracted text was capped at {MAX_FILE_TEXT_CHARS:,} characters."
    return text, pages, note


def _public(row) -> dict[str, Any]:
    keys = set(row.keys())
    return {"id": row["id"], "name": row["name"], "extension": row["extension"],
            "size_bytes": row["size_bytes"], "characters": row["characters"],
            "word_count": row["word_count"], "page_count": row["page_count"],
            "extraction_note": row["extraction_note"], "knowledge_enabled": bool(row["knowledge_enabled"]),
            "collection_id": row["collection_id"] if "collection_id" in keys else None,
            "collection_name": row["collection_name"] if "collection_name" in keys else None,
            "created_at": row["created_at"]}


def _collection_public(row) -> dict[str, Any]:
    return {"id": row["id"], "name": row["name"],
            "knowledge_enabled": bool(row["knowledge_enabled"]),
            "file_count": int(row["file_count"] or 0),
            "included_count": int(row["included_count"] or 0),
            "created_at": row["created_at"]}


class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class CollectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    knowledge_enabled: bool | None = None


class FileCollectionUpdate(BaseModel):
    collection_id: int | None = None


@router.get("/collections")
def list_collections(uid: int = Depends(require_user)):
    with get_conn() as c:
        rows = c.execute("""SELECT col.id,col.name,col.knowledge_enabled,col.created_at,
            COUNT(f.id) AS file_count,
            SUM(CASE WHEN f.knowledge_enabled=1 AND col.knowledge_enabled=1 THEN 1 ELSE 0 END) AS included_count
            FROM library_collections col LEFT JOIN library_files f
              ON f.collection_id=col.id AND f.user_id=col.user_id
            WHERE col.user_id=? GROUP BY col.id ORDER BY col.name COLLATE NOCASE""", (uid,)).fetchall()
        unfiled = c.execute("SELECT COUNT(*) FROM library_files WHERE user_id=? AND collection_id IS NULL", (uid,)).fetchone()[0]
        total = c.execute("SELECT COUNT(*) FROM library_files WHERE user_id=?", (uid,)).fetchone()[0]
    return {"collections": [_collection_public(r) for r in rows], "unfiled_count": unfiled, "total_files": total}


@router.post("/collections")
def create_collection(body: CollectionCreate, uid: int = Depends(require_user)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Collection name cannot be empty")
    with get_conn() as c:
        try:
            cur = c.execute("INSERT INTO library_collections (user_id,name) VALUES (?,?)", (uid, name))
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise HTTPException(409, "A collection with that name already exists") from exc
            raise
        row = c.execute("""SELECT col.id,col.name,col.knowledge_enabled,col.created_at,
            0 AS file_count,0 AS included_count FROM library_collections col WHERE col.id=? AND col.user_id=?""",
            (cur.lastrowid, uid)).fetchone()
    return {"ok": True, "collection": _collection_public(row)}


@router.patch("/collections/{collection_id}")
def update_collection(collection_id: int, body: CollectionUpdate, uid: int = Depends(require_user)):
    if body.name is None and body.knowledge_enabled is None:
        raise HTTPException(400, "No collection changes were provided")
    with get_conn() as c:
        row = c.execute("SELECT id FROM library_collections WHERE id=? AND user_id=?", (collection_id, uid)).fetchone()
        if not row:
            raise HTTPException(404, "Collection not found")
        if body.name is not None:
            name = body.name.strip()
            if not name:
                raise HTTPException(400, "Collection name cannot be empty")
            try:
                c.execute("UPDATE library_collections SET name=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND user_id=?", (name, collection_id, uid))
            except Exception as exc:
                if "UNIQUE" in str(exc).upper():
                    raise HTTPException(409, "A collection with that name already exists") from exc
                raise
        if body.knowledge_enabled is not None:
            c.execute("UPDATE library_collections SET knowledge_enabled=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND user_id=?",
                      (int(body.knowledge_enabled), collection_id, uid))
        updated = c.execute("""SELECT col.id,col.name,col.knowledge_enabled,col.created_at,
            (SELECT COUNT(*) FROM library_files f WHERE f.collection_id=col.id AND f.user_id=col.user_id) AS file_count,
            (SELECT COUNT(*) FROM library_files f WHERE f.collection_id=col.id AND f.user_id=col.user_id AND f.knowledge_enabled=1 AND col.knowledge_enabled=1) AS included_count
            FROM library_collections col WHERE col.id=? AND col.user_id=?""", (collection_id, uid)).fetchone()
    return {"ok": True, "collection": _collection_public(updated)}


@router.delete("/collections/{collection_id}")
def delete_collection(collection_id: int, uid: int = Depends(require_user)):
    with get_conn() as c:
        row = c.execute("SELECT id,name,knowledge_enabled FROM library_collections WHERE id=? AND user_id=?", (collection_id, uid)).fetchone()
        if not row:
            raise HTTPException(404, "Collection not found")
        # If the whole folder was excluded, preserve that effective exclusion after
        # moving its files to Unfiled; never silently make them discoverable again.
        if not bool(row["knowledge_enabled"]):
            c.execute("UPDATE library_files SET knowledge_enabled=0 WHERE collection_id=? AND user_id=?", (collection_id, uid))
        moved_count = c.execute("SELECT COUNT(*) FROM library_files WHERE collection_id=? AND user_id=?", (collection_id, uid)).fetchone()[0]
        c.execute("UPDATE library_files SET collection_id=NULL WHERE collection_id=? AND user_id=?", (collection_id, uid))
        c.execute("DELETE FROM library_collections WHERE id=? AND user_id=?", (collection_id, uid))
    return {"ok": True, "moved_to_unfiled": True, "name": row["name"], "moved_files": moved_count,
            "preserved_exclusion": not bool(row["knowledge_enabled"])}


@router.get("")
def list_files(uid: int = Depends(require_user)):
    with get_conn() as c:
        rows = c.execute("SELECT f.id,f.name,f.extension,f.size_bytes,f.characters,f.word_count,f.page_count,f.extraction_note,f.knowledge_enabled,f.collection_id,col.name AS collection_name,f.created_at "
                         "FROM library_files f LEFT JOIN library_collections col ON col.id=f.collection_id AND col.user_id=f.user_id "
                         "WHERE f.user_id=? ORDER BY f.id DESC", (uid,)).fetchall()
        totals = c.execute("SELECT COUNT(*) AS files,COALESCE(SUM(f.characters),0) AS characters,"
                           "COALESCE(SUM(CASE WHEN f.knowledge_enabled=1 AND (f.collection_id IS NULL OR col.knowledge_enabled=1) THEN 1 ELSE 0 END),0) AS included "
                           "FROM library_files f LEFT JOIN library_collections col ON col.id=f.collection_id AND col.user_id=f.user_id "
                           "WHERE f.user_id=?", (uid,)).fetchone()
    return {"files": [_public(r) for r in rows], "stats": dict(totals), "max_files": MAX_FILES_PER_USER,
            "max_file_mb": MAX_LIBRARY_UPLOAD_BYTES // (1024 * 1024),
            "max_zip_mb": MAX_LIBRARY_ZIP_UPLOAD_BYTES // (1024 * 1024),
            "max_characters_per_file": MAX_FILE_TEXT_CHARS}


def _hash_upload(file: UploadFile) -> str:
    digest = hashlib.sha256()
    file.file.seek(0)
    while True:
        chunk = file.file.read(1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
    file.file.seek(0)
    return digest.hexdigest()


@router.post("")
def upload_file(file: UploadFile = File(...), collection_id: int | None = Form(default=None), uid: int = Depends(require_user)):
    filename = Path((file.filename or "").replace("\\", "/")).name.strip()[:180]
    if not filename or filename in {".", ".."}:
        raise HTTPException(400, "Choose a file with a valid filename")
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED:
        supported = ", ".join(sorted(ALLOWED))
        raise HTTPException(415, f"Unsupported file type. Supported formats: {supported}. Save legacy .doc files as .docx first.")
    try:
        if extension == ".zip":
            size_bytes = check_upload_size(file, MAX_LIBRARY_ZIP_UPLOAD_BYTES)
            # Code archives are read directly from the upload spool. This avoids
            # allocating a second 100-250MB bytes object just to inspect the ZIP.
            from app.zipcode import read_zip
            file.file.seek(0)
            text = read_zip(file.file)
            pages = None
            note = "Indexed source files from this ZIP without extracting or executing repository files. Eshu selects relevant files for each question."
            digest = _hash_upload(file)
        else:
            data = read_upload(file, MAX_LIBRARY_UPLOAD_BYTES)
            size_bytes = len(data)
            text, pages, note = _extract(data, filename)
            digest = hashlib.sha256(data).hexdigest()
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"Could not extract text from {filename}") from exc
    with get_conn() as c:
        count = c.execute("SELECT COUNT(*) FROM library_files WHERE user_id=?", (uid,)).fetchone()[0]
        if count >= MAX_FILES_PER_USER:
            raise HTTPException(413, f"Your file library is limited to {MAX_FILES_PER_USER} files")
        total = c.execute("SELECT COALESCE(SUM(characters),0) FROM library_files WHERE user_id=?", (uid,)).fetchone()[0]
        if total + len(text) > MAX_TOTAL_TEXT_CHARS:
            raise HTTPException(413, f"Your file library has reached its {MAX_TOTAL_TEXT_CHARS:,}-character storage limit")
        duplicate = c.execute("SELECT id,name FROM library_files WHERE user_id=? AND content_hash=?", (uid, digest)).fetchone()
        if duplicate:
            raise HTTPException(409, f"This file is already in your library as '{duplicate['name']}'")
        if collection_id is not None and not c.execute("SELECT 1 FROM library_collections WHERE id=? AND user_id=?", (collection_id, uid)).fetchone():
            raise HTTPException(404, "Destination collection not found")
        cur = c.execute("""INSERT INTO library_files
            (user_id,name,extension,content,content_hash,size_bytes,characters,word_count,page_count,extraction_note,collection_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, filename, extension, text, digest, size_bytes, len(text), len(text.split()), pages, note, collection_id))
        row = c.execute("SELECT f.id,f.name,f.extension,f.size_bytes,f.characters,f.word_count,f.page_count,f.extraction_note,f.knowledge_enabled,f.collection_id,col.name AS collection_name,f.created_at "
                        "FROM library_files f LEFT JOIN library_collections col ON col.id=f.collection_id AND col.user_id=f.user_id "
                        "WHERE f.id=? AND f.user_id=?", (cur.lastrowid, uid)).fetchone()
    result = _public(row)
    from app.brain import safe_sync
    safe_sync()  # index now, so the first question is not slowed down
    from app.automations import emit_event
    emit_event(uid, "file_uploaded", {"file_id": result["id"], "file_name": result["name"], "extension": result["extension"], "collection_name": result["collection_name"]}, f"library-file:{result['id']}")
    return {"ok": True, "file": result}


@router.patch("/{file_id}/collection")
def move_file_to_collection(file_id: int, body: FileCollectionUpdate, uid: int = Depends(require_user)):
    with get_conn() as c:
        if not c.execute("SELECT 1 FROM library_files WHERE id=? AND user_id=?", (file_id, uid)).fetchone():
            raise HTTPException(404, "File not found")
        current = c.execute("""SELECT f.collection_id,col.knowledge_enabled AS current_collection_enabled
            FROM library_files f LEFT JOIN library_collections col ON col.id=f.collection_id AND col.user_id=f.user_id
            WHERE f.id=? AND f.user_id=?""", (file_id, uid)).fetchone()
        if body.collection_id is not None and not c.execute("SELECT 1 FROM library_collections WHERE id=? AND user_id=?", (body.collection_id, uid)).fetchone():
            raise HTTPException(404, "Destination collection not found")
        # Moving a file out of an excluded collection must not implicitly enable it.
        if current["collection_id"] is not None and current["current_collection_enabled"] == 0:
            c.execute("UPDATE library_files SET collection_id=?,knowledge_enabled=0 WHERE id=? AND user_id=?", (body.collection_id, file_id, uid))
        else:
            c.execute("UPDATE library_files SET collection_id=? WHERE id=? AND user_id=?", (body.collection_id, file_id, uid))
    return {"ok": True, "collection_id": body.collection_id}


@router.get("/{file_id}/preview")
def preview_file(file_id: int, uid: int = Depends(require_user)):
    with get_conn() as c:
        row = c.execute("SELECT name,content,characters FROM library_files WHERE id=? AND user_id=?", (file_id, uid)).fetchone()
    if not row:
        raise HTTPException(404, "File not found")
    return {"name": row["name"], "text": row["content"][:PREVIEW_CHARS],
            "characters": row["characters"], "truncated": row["characters"] > PREVIEW_CHARS}


class FileKnowledge(BaseModel):
    enabled: bool = Field(...)


@router.post("/{file_id}/knowledge")
def toggle_file_knowledge(file_id: int, body: FileKnowledge, uid: int = Depends(require_user)):
    with get_conn() as c:
        result = c.execute("UPDATE library_files SET knowledge_enabled=? WHERE id=? AND user_id=?",
                           (int(body.enabled), file_id, uid))
        if result.rowcount == 0:
            raise HTTPException(404, "File not found")
    return {"ok": True, "enabled": body.enabled}


@router.delete("/{file_id}")
def delete_file(file_id: int, uid: int = Depends(require_user)):
    with get_conn() as c:
        result = c.execute("DELETE FROM library_files WHERE id=? AND user_id=?", (file_id, uid))
        if result.rowcount == 0:
            raise HTTPException(404, "File not found")
        # Embeddings are content-hash cached and may also be used by other sources;
        # orphan cleanup is deferred to the normal cache maintenance path.
    from app.brain import safe_sync
    safe_sync()  # remove its passages from the Brain now
    return {"ok": True}
