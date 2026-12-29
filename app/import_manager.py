"""Preview-first, user-scoped imports for external AI conversation exports."""
from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.agent import suggest_facts
from app.auth import require_user
from app.config import EXPORTS_DIR, MAX_UPLOAD_BYTES
from app.db import get_conn
from app.features import own
from app.importers import detect_provider, parse_export

router = APIRouter(prefix="/api")
PREVIEW_ROOT = EXPORTS_DIR / "import-previews"
PREVIEW_TTL_SECONDS = 6 * 60 * 60
UPLOAD_CHUNK = 1024 * 1024


def init_import_manager() -> None:
    with get_conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS import_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            provider TEXT NOT NULL,
            filename TEXT NOT NULL,
            total_conversations INTEGER NOT NULL DEFAULT 0,
            imported_conversations INTEGER NOT NULL DEFAULT 0,
            skipped_duplicates INTEGER NOT NULL DEFAULT 0,
            messages_imported INTEGER NOT NULL DEFAULT 0,
            notes_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_import_history_user ON import_history(user_id, id DESC)")


def _safe_extension(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".tar.gz"):
        return ".tar.gz"
    for ext in (".tar.gz", ".jsonl", ".zip", ".tgz", ".json", ".html"):
        if lower.endswith(ext):
            return ext
    raise HTTPException(400, "Supported exports: .zip, .tgz, .tar.gz, .json, .jsonl, or .html")


def _preview_path(user_id: int, job_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise HTTPException(404, "Import preview not found")
    return PREVIEW_ROOT / str(user_id) / f"{job_id}.json.gz"


def _cleanup_previews() -> None:
    PREVIEW_ROOT.mkdir(parents=True, exist_ok=True)
    cutoff = datetime.now(timezone.utc).timestamp() - PREVIEW_TTL_SECONDS
    for user_dir in PREVIEW_ROOT.iterdir():
        if not user_dir.is_dir():
            continue
        for path in user_dir.glob("*.json.gz"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            if not any(user_dir.iterdir()):
                user_dir.rmdir()
        except OSError:
            pass


def _load_preview(user_id: int, job_id: str) -> dict[str, Any]:
    path = _preview_path(user_id, job_id)
    if not path.is_file():
        raise HTTPException(404, "Import preview expired or not found. Upload the export again.")
    try:
        if datetime.now(timezone.utc).timestamp() - path.stat().st_mtime > PREVIEW_TTL_SECONDS:
            path.unlink(missing_ok=True)
            raise HTTPException(410, "Import preview expired. Upload the export again.")
        with gzip.open(path, "rt", encoding="utf-8") as src:
            return json.load(src)
    except HTTPException:
        raise
    except (OSError, EOFError, json.JSONDecodeError):
        path.unlink(missing_ok=True)
        raise HTTPException(500, "Could not read the saved import preview")


def _existing_ids(user_id: int, provider: str) -> set[str]:
    with get_conn() as c:
        rows = c.execute("SELECT external_id FROM chats WHERE user_id=? AND source_provider=? AND external_id IS NOT NULL",
                         (user_id, provider)).fetchall()
    return {str(row[0]) for row in rows}


def _summarize(conversation: dict, duplicate_ids: set[str]) -> dict:
    messages = conversation.get("messages") or []
    user_text = next((m.get("content", "") for m in messages if m.get("role") == "user" and m.get("content")), "")
    return {
        "external_id": str(conversation.get("external_id", "")),
        "title": str(conversation.get("title") or "Imported chat")[:180],
        "at": conversation.get("at"),
        "message_count": len(messages),
        "attachment_count": sum(len(m.get("attachments") or []) for m in messages),
        "snippet": str(user_text)[:180],
        "duplicate": str(conversation.get("external_id", "")) in duplicate_ids,
    }


@router.post("/imports/{provider}/preview")
async def preview_import(provider: str, file: UploadFile = File(...), uid: int = Depends(require_user)):
    provider = provider.lower().strip()
    if provider not in {"auto", "chatgpt", "claude", "gemini", "generic", "eshu"}:
        raise HTTPException(404, "Unknown AI provider")
    filename = Path((file.filename or "export.zip").replace("\\", "/")).name[:180]
    extension = _safe_extension(filename)
    job_id = uuid.uuid4().hex
    work_dir = EXPORTS_DIR / "import-work" / str(uid)
    work_dir.mkdir(parents=True, exist_ok=True)
    upload_path = work_dir / f"{job_id}{extension}"
    written = 0
    try:
        with open(upload_path, "wb") as dst:
            os.chmod(upload_path, 0o600)
            while chunk := await file.read(UPLOAD_CHUNK):
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"Export exceeds the configured {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit")
                dst.write(chunk)
        try:
            if provider == "auto":
                provider = await asyncio.to_thread(detect_provider, upload_path)
                if not provider:
                    raise HTTPException(422, "Couldn't tell which service made this export. Choose it from the list and try again.")
            conversations, notes = await asyncio.to_thread(parse_export, provider, upload_path, job_id)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, f"Could not read that export: {str(exc)[:180]}") from exc
    finally:
        upload_path.unlink(missing_ok=True)
        shutil.rmtree(upload_path.parent / f"parsed-{job_id}", ignore_errors=True)

    if not conversations:
        raise HTTPException(422, "No conversations were found. Check the selected provider and export file.")

    _cleanup_previews()
    PREVIEW_ROOT.mkdir(parents=True, exist_ok=True)
    user_dir = PREVIEW_ROOT / str(uid)
    user_dir.mkdir(parents=True, exist_ok=True)
    preview_data = {
        "job_id": job_id, "user_id": uid, "provider": provider, "filename": filename,
        "created_at": datetime.now(timezone.utc).isoformat(), "notes": notes,
        "conversations": conversations,
    }
    preview_path = _preview_path(uid, job_id)
    with gzip.open(preview_path, "wt", encoding="utf-8") as dst:
        json.dump(preview_data, dst, ensure_ascii=False, separators=(",", ":"))
    os.chmod(preview_path, 0o600)

    duplicate_ids = _existing_ids(uid, provider)
    summaries = [_summarize(item, duplicate_ids) for item in conversations]
    return {
        "job_id": job_id, "provider": provider, "filename": filename,
        "total_conversations": len(conversations),
        "total_messages": sum(item["message_count"] for item in summaries),
        "attachment_references": sum(item["attachment_count"] for item in summaries),
        "new_conversations": sum(not item["duplicate"] for item in summaries),
        "duplicates": sum(item["duplicate"] for item in summaries),
        "notes": notes, "items": summaries[:50], "offset": 0, "limit": 50,
        "preview_expires_in_seconds": PREVIEW_TTL_SECONDS,
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
    }


@router.get("/imports/previews/{job_id}")
def get_import_preview(job_id: str, q: str = "", status: str = "all", offset: int = 0, limit: int = 50,
                       uid: int = Depends(require_user)):
    data = _load_preview(uid, job_id)
    provider = data["provider"]
    duplicate_ids = _existing_ids(uid, provider)
    normalized_status = status if status in {"all", "new", "duplicates"} else "all"
    query = q.strip().casefold()[:160]
    matches = []
    for conv in data["conversations"]:
        summary = _summarize(conv, duplicate_ids)
        if normalized_status == "new" and summary["duplicate"]:
            continue
        if normalized_status == "duplicates" and not summary["duplicate"]:
            continue
        if query and query not in summary["title"].casefold() and query not in summary["snippet"].casefold():
            continue
        matches.append(summary)
    bounded_limit = max(10, min(100, limit))
    bounded_offset = max(0, min(offset, max(0, len(matches))))
    return {"items": matches[bounded_offset:bounded_offset + bounded_limit], "total": len(matches),
            "offset": bounded_offset, "limit": bounded_limit, "provider": provider,
            "filename": data["filename"], "notes": data.get("notes", [])}


class ImportCommit(BaseModel):
    job_id: str
    project_id: int | None = None
    select_all_new: bool = True
    include_ids: list[str] = Field(default_factory=list, max_length=50_000)
    exclude_ids: list[str] = Field(default_factory=list, max_length=50_000)
    suggest_memories: bool = False


@router.post("/imports/commit")
async def commit_import(body: ImportCommit, uid: int = Depends(require_user)):
    data = _load_preview(uid, body.job_id)
    provider = data["provider"]
    if body.project_id is not None:
        with get_conn() as c:
            own(c, "projects", body.project_id, uid)

    duplicate_ids = _existing_ids(uid, provider)
    include = set(body.include_ids)
    exclude = set(body.exclude_ids)
    imported = skipped = message_count = 0
    suggestion_texts: list[tuple[str, str]] = []
    selected = []
    for conv in data["conversations"]:
        external_id = str(conv.get("external_id", ""))
        if not external_id or external_id in duplicate_ids:
            if external_id in duplicate_ids:
                skipped += 1
            continue
        choose = (body.select_all_new and external_id not in exclude) or (not body.select_all_new and external_id in include)
        if choose:
            selected.append(conv)

    if not selected:
        raise HTTPException(400, "No new conversations are selected for import")

    with get_conn() as conn:
        for conv in selected:
            # Recheck inside the write transaction in case another import completed after preview.
            exists = conn.execute("SELECT id FROM chats WHERE user_id=? AND source_provider=? AND external_id=?",
                                  (uid, provider, conv["external_id"])).fetchone()
            if exists:
                skipped += 1
                continue
            chat_id = conn.execute(
                "INSERT INTO chats (user_id,project_id,title,external_id,source_provider,created_at) "
                "VALUES (?,?,?,?,?,COALESCE(?,CURRENT_TIMESTAMP))",
                (uid, body.project_id, conv["title"][:180], conv["external_id"], provider, conv.get("at")),
            ).lastrowid
            for message in conv.get("messages", []):
                attachments = message.get("attachments") or []
                conn.execute(
                    "INSERT INTO messages (chat_id,role,content,attachments,created_at) VALUES (?,?,?,?,COALESCE(?,CURRENT_TIMESTAMP))",
                    (chat_id, message["role"], message.get("content", ""), json.dumps(attachments, ensure_ascii=False) if attachments else None,
                     message.get("at")),
                )
                message_count += 1
                if message.get("role") == "user" and message.get("content"):
                    suggestion_texts.append((message.get("at") or "", message["content"]))
            imported += 1

        notes = data.get("notes", [])
        conn.execute("""INSERT INTO import_history
            (user_id,provider,filename,total_conversations,imported_conversations,skipped_duplicates,messages_imported,notes_json)
            VALUES (?,?,?,?,?,?,?,?)""",
            (uid, provider, data["filename"], len(data["conversations"]), imported, skipped, message_count,
             json.dumps(notes, ensure_ascii=False)),
        )

    if body.suggest_memories and suggestion_texts:
        await asyncio.to_thread(suggest_facts, uid, [text for _, text in sorted(suggestion_texts, reverse=True)])

    _preview_path(uid, body.job_id).unlink(missing_ok=True)
    return {"imported_chats": imported, "skipped_duplicates": skipped, "imported_messages": message_count,
            "memory_suggestions_requested": body.suggest_memories, "notes": data.get("notes", [])}


@router.delete("/imports/previews/{job_id}")
def cancel_import_preview(job_id: str, uid: int = Depends(require_user)):
    path = _preview_path(uid, job_id)
    if not path.exists():
        raise HTTPException(404, "Import preview not found")
    path.unlink(missing_ok=True)
    return {"ok": True}


@router.get("/imports/history")
def import_history(uid: int = Depends(require_user)):
    with get_conn() as c:
        rows = c.execute("SELECT id,provider,filename,total_conversations,imported_conversations,skipped_duplicates,messages_imported,notes_json,created_at "
                         "FROM import_history WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,)).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        try:
            item["notes"] = json.loads(item.pop("notes_json") or "[]")
        except (ValueError, TypeError):
            item["notes"] = []
        output.append(item)
    return output
