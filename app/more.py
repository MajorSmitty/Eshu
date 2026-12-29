import json, logging, re
from urllib.parse import quote
import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from app import footers
from app.auth import require_admin, require_user
from app.backup import log
from app.config import OLLAMA_BASE_URL
from app.db import get_conn
from app.features import own

from app.textdocs import convert_text
router = APIRouter(prefix="/api")

def init_more() -> None:
    with get_conn() as c:
        if "archived" not in [r[1] for r in c.execute("PRAGMA table_info(projects)")]:
            c.execute("ALTER TABLE projects ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")

class Archive(BaseModel):
    archived: bool

@router.post("/projects/{pid}/archive")
def archive_project(pid: int, body: Archive, uid: int = Depends(require_user)):
    with get_conn() as c:
        own(c, "projects", pid, uid)
        c.execute("UPDATE projects SET archived=? WHERE id=?", (int(body.archived), pid))
    return {"ok": True}

@router.get("/chats/{chat_id}/export")
def export_chat(chat_id: int, format: str = "md", uid: int = Depends(require_user)):
    with get_conn() as c:
        own(c, "chats", chat_id, uid)
        title = c.execute("SELECT title FROM chats WHERE id=?", (chat_id,)).fetchone()[0]
        rows = c.execute("SELECT role, content FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)).fetchall()
    text = f"# {title}\n\n" + "\n\n".join(f"## {'You' if r['role'] == 'user' else 'Eshu'}\n\n{r['content']}" for r in map(footers.clean_message, rows))
    data = text.encode()
    if format in ("docx", "pdf"):
        try:
            data = convert_text(data, "md", format)
        except Exception:
            logging.exception("Chat export failed")
            raise HTTPException(500, "Could not create that file")
    elif format != "md":
        raise HTTPException(400, "Unknown format")
    name = re.sub(r'[\\/:*?"<>|\s]+', " ", title).strip()[:60] or "chat"
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name + '.' + format)}"})

# ---- Ollama models (admin) ----
class Model(BaseModel):
    name: str

@router.get("/manage/models")
def installed(admin: int = Depends(require_admin)):
    try:
        r = httpx.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=20)
        r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, "Ollama is not reachable")
    return [{"name": m["name"], "size": m.get("size", 0)} for m in r.json()["models"]]

@router.post("/manage/models/pull")
def pull(body: Model, admin: int = Depends(require_admin)):
    with get_conn() as c:
        log(c, admin, "started a model download:", body.name)
    def progress():
        try:
            with httpx.stream("POST", f"{OLLAMA_BASE_URL}/api/pull", json={"model": body.name}, timeout=None) as r:
                for line in r.iter_lines():
                    if line:
                        yield line + "\n"
        except httpx.HTTPError:
            yield json.dumps({"error": "Ollama is not reachable"}) + "\n"
    return StreamingResponse(progress(), media_type="application/x-ndjson")

@router.post("/manage/models/delete")
def remove_model(body: Model, admin: int = Depends(require_admin)):
    r = httpx.request("DELETE", f"{OLLAMA_BASE_URL}/api/delete", json={"model": body.name}, timeout=60)
    if not r.is_success:
        raise HTTPException(502, "Ollama could not remove that model")
    with get_conn() as c:
        log(c, admin, "removed the model", body.name)
    return {"ok": True}

