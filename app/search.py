"""Unified, user-scoped search across Eshu's existing workspace data."""
from __future__ import annotations

import re
from fastapi import APIRouter, Depends, Query
from app.auth import require_user
from app.db import get_conn

router = APIRouter(prefix="/api/universal-search", tags=["search"])
VALID_TYPES = {"all", "conversation", "project", "file", "document", "note", "repository", "repository_file", "skill", "prompt", "memory"}


def _like(value: str) -> str:
    return "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def _snippet(content: str, query: str, width: int = 220) -> str:
    text = re.sub(r"\s+", " ", content or "").strip()
    if not text:
        return ""
    at = text.casefold().find(query.casefold())
    if at < 0:
        return text[:width] + ("…" if len(text) > width else "")
    start = max(0, at - width // 3)
    end = min(len(text), start + width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def _add(results: list[dict], kind: str, row, query: str, **extra) -> None:
    title = str(row["title"] or "Untitled")
    content = row["content"] if "content" in row.keys() else title
    title_match = query.casefold() in title.casefold()
    snippet = title if title_match and query.casefold() not in str(content or "").casefold() else _snippet(content, query)
    score = (5 if title.casefold() == query.casefold() else 3 if title_match else 0) + (1 if query.casefold() in snippet.casefold() else 0)
    results.append({"type": kind, "id": int(row["id"]), "title": title, "snippet": snippet,
                    "updated_at": row["updated_at"] if "updated_at" in row.keys() else None,
                    "score": score, **extra})


@router.get("")
def universal_search(
    q: str = Query(..., min_length=2, max_length=120),
    type: str = Query("all"),
    limit: int = Query(40, ge=1, le=100),
    uid: int = Depends(require_user),
):
    query = q.strip()
    if len(query) < 2:
        return {"query": query, "results": [], "total": 0}
    kind = type if type in VALID_TYPES else "all"
    like = _like(query)
    results: list[dict] = []
    with get_conn() as c:
        if kind in ("all", "conversation"):
            rows = c.execute("""
                SELECT c.id,c.title,c.created_at AS updated_at,m.content
                FROM chats c JOIN messages m ON m.chat_id=c.id
                WHERE c.user_id=? AND (c.title LIKE ? ESCAPE '!' OR m.content LIKE ? ESCAPE '!')
                ORDER BY c.created_at DESC,c.id DESC,m.id DESC LIMIT 400
            """, (uid, like, like)).fetchall()
            seen = set()
            for row in rows:
                if row["id"] in seen:
                    continue
                seen.add(row["id"])
                _add(results, "conversation", row, query, chat_id=int(row["id"]), source="browser")
                if len(seen) >= 30:
                    break
            # Include empty chats whose titles match.
            rows = c.execute("SELECT id,title,created_at AS updated_at,title AS content FROM chats WHERE user_id=? AND title LIKE ? ESCAPE '!' ORDER BY created_at DESC LIMIT 30", (uid, like)).fetchall()
            for row in rows:
                if not any(r.get("source") == "browser" and r.get("chat_id") == row["id"] for r in results):
                    _add(results, "conversation", row, query, chat_id=int(row["id"]), source="browser")
            discord_rows = c.execute("""
                SELECT d.id,d.title,d.updated_at,m.content
                FROM discord_conversations d JOIN discord_messages m ON m.conversation_id=d.id
                WHERE d.owner_id=? AND (d.title LIKE ? ESCAPE '!' OR m.content LIKE ? ESCAPE '!')
                ORDER BY d.updated_at DESC,d.id DESC,m.id DESC LIMIT 300
            """, (uid, like, like)).fetchall()
            discord_seen = set()
            for row in discord_rows:
                if row["id"] in discord_seen:
                    continue
                discord_seen.add(row["id"])
                _add(results, "conversation", row, query, source="discord", discord_conversation_id=int(row["id"]))
                if len(discord_seen) >= 30:
                    break
            discord_titles = c.execute("SELECT id,title,updated_at,title AS content FROM discord_conversations WHERE owner_id=? AND title LIKE ? ESCAPE '!' ORDER BY updated_at DESC LIMIT 30", (uid, like)).fetchall()
            for row in discord_titles:
                if not any(r.get("source") == "discord" and r.get("discord_conversation_id") == row["id"] for r in results):
                    _add(results, "conversation", row, query, source="discord", discord_conversation_id=int(row["id"]))

        if kind in ("all", "project"):
            for row in c.execute("SELECT id,name AS title,created_at AS updated_at,name AS content FROM projects WHERE user_id=? AND name LIKE ? ESCAPE '!' LIMIT 30", (uid, like)):
                _add(results, "project", row, query, project_id=int(row["id"]))

        if kind in ("all", "file"):
            for row in c.execute("SELECT id,name AS title,created_at AS updated_at,content FROM library_files WHERE user_id=? AND (name LIKE ? ESCAPE '!' OR content LIKE ? ESCAPE '!') ORDER BY created_at DESC LIMIT 30", (uid, like, like)):
                _add(results, "file", row, query)

        if kind in ("all", "document"):
            for row in c.execute("SELECT id,name AS title,created_at AS updated_at,content,project_id FROM documents WHERE user_id=? AND (name LIKE ? ESCAPE '!' OR content LIKE ? ESCAPE '!') ORDER BY id DESC LIMIT 30", (uid, like, like)):
                _add(results, "document", row, query, project_id=row["project_id"])

        if kind in ("all", "note"):
            for row in c.execute("SELECT id,title,updated_at,body AS content FROM notes WHERE user_id=? AND (title LIKE ? ESCAPE '!' OR body LIKE ? ESCAPE '!') ORDER BY id DESC LIMIT 30", (uid, like, like)):
                _add(results, "note", row, query)

        if kind in ("all", "repository"):
            for row in c.execute("SELECT id,name AS title,updated_at,name AS content,project_id FROM repositories WHERE user_id=? AND name LIKE ? ESCAPE '!' ORDER BY updated_at DESC LIMIT 30", (uid, like)):
                _add(results, "repository", row, query, repository_id=int(row["id"]), project_id=row["project_id"])

        if kind in ("all", "repository_file"):
            rows = c.execute("""
                SELECT f.id,f.path AS title,f.created_at AS updated_at,f.content,f.repository_id,r.name AS repository_name
                FROM repository_files f JOIN repositories r ON r.id=f.repository_id AND r.user_id=f.user_id
                WHERE f.user_id=? AND (f.path LIKE ? ESCAPE '!' OR f.content LIKE ? ESCAPE '!')
                ORDER BY f.id DESC LIMIT 40
            """, (uid, like, like)).fetchall()
            for row in rows:
                _add(results, "repository_file", row, query, repository_id=int(row["repository_id"]), repository_name=row["repository_name"], path=row["title"])

        if kind in ("all", "skill"):
            for row in c.execute("SELECT id,name AS title,created_at AS updated_at,description || char(10) || instructions AS content,description FROM skills WHERE user_id=? AND (name LIKE ? ESCAPE '!' OR description LIKE ? ESCAPE '!' OR instructions LIKE ? ESCAPE '!') ORDER BY id DESC LIMIT 30", (uid, like, like, like)):
                _add(results, "skill", row, query, description=row["description"])

        if kind in ("all", "prompt"):
            for row in c.execute("SELECT id,title,body AS content,mode FROM prompts WHERE user_id=? AND (title LIKE ? ESCAPE '!' OR body LIKE ? ESCAPE '!') ORDER BY id DESC LIMIT 30", (uid, like, like)):
                _add(results, "prompt", row, query, mode=row["mode"])

        if kind in ("all", "memory"):
            for row in c.execute("SELECT id,category AS title,updated_at,text AS content FROM facts WHERE user_id=? AND excluded=0 AND text LIKE ? ESCAPE '!' ORDER BY importance DESC,id DESC LIMIT 30", (uid, like)):
                _add(results, "memory", row, query)

    results.sort(key=lambda item: (item["score"], item.get("updated_at") or ""), reverse=True)
    trimmed = results[:limit]
    return {"query": query, "results": trimmed, "total": len(results)}
