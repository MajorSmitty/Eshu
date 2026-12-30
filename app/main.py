import asyncio
from contextlib import aclosing
import json
import re
import time
from pathlib import Path
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from app.auth import (
    COOKIE_NAME,
    create_session,
    hash_password,
    require_admin,
    require_user,
    verify_password,
)
from app.db import get_conn, init_db
from app.knowledge import router as knowledge_router, init_knowledge, retrieve_knowledge
from app.ollama_client import EFFORT, NUM_CTX, STATS
from app.config import BASE_DATA_DIR, MAX_REQUEST_BODY_BYTES
from app.tools import chat_with_tools
from app import calendar_chat
from app.agent import router as agent_router, check_quotes, upcoming
from app.convert import router as convert_router
from app.extras import router as extras_router
from app.danger import router as danger_router
from app.recovery import router as recovery_router
from app import encyclopedia
from app.about import start_watch
from app.guide import router as guide_router, context_for as guide_context
from app.backup import router as backup_router, init_backups, start_daily, log as audit_log, log_named
from app.more import router as more_router, init_more
from app.security import Security, RequestBodyLimit, failed, succeeded, throttled
from app.ollama_client import list_models, stream_chat
from app.prompts import build_system_prompt
from app import footers
from app.turns import in_turn
from app.skills import router as skills_router, relevant_skill_blocks_for_user, used_footer
from app.router import route
from app.research import research, guidance
from app.accounts import router as accounts_router
from app.images import router as image_router
from app.attachments import router as attach_router, Attachment, build_messages, check, has_zip, vision_model
from app.features import router as features_router, init_features, own
from app.library import router as library_router, init_library
from app.automations import router as automations_router, init_automations, start_automation_worker, stop_automation_worker
from app.import_manager import router as import_router, init_import_manager
from app.repositories import router as repositories_router, init_repository_intelligence, retrieve_repository_context, verify_repository_citations, compact_repository_sources
from app.search import router as search_router
from app.events import router as events_router, start_reminders
from app.about import router as about_router
from app.auth import init_sessions, source_of, router as sessions_router
from app.system_monitor import router as system_monitor_router, watch_services
from app.notifications import router as notifications_router, init_notifications
from app.analytics import router as analytics_router, init_analytics, record_api_request, record_model_turn

app = FastAPI(title="Eshu Local AI", docs_url=None, redoc_url=None, openapi_url=None)
# Starlette wraps middleware in reverse registration order. Keep Security outside
# the body limiter so even 413 responses include Eshu's security headers.
app.add_middleware(RequestBodyLimit, max_bytes=MAX_REQUEST_BODY_BYTES)
app.add_middleware(Security)

@app.middleware("http")
async def collect_api_performance(request: Request, call_next):
    started_at = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        path = request.url.path
        if path.startswith("/api/") and not path.startswith("/api/analytics/") and path not in QUIET_PATHS:
            # Store route templates where available; never store query strings or request bodies.
            route = request.scope.get("route")
            route_path = getattr(route, "path", path)
            record_api_request(request.method, route_path, status_code, (time.perf_counter() - started_at) * 1000)

WEB_DIST_DIR = Path("web/dist")
ASSETS_DIR = WEB_DIST_DIR / "assets"

if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")

@app.on_event("startup")
def on_startup() -> None:
    quiet_log()
    init_db()
    init_sessions()
    init_notifications()
    init_analytics()
    init_features()
    init_library()
    init_folders()
    catalog.init_models()
    init_knowledge()
    init_backups()
    init_more()
    init_discord()
    init_tts_preferences()
    init_automations()
    init_import_manager()
    init_repository_intelligence()
    with get_conn() as conn:
        # Once: the old automatic "llama3.1" default now means Auto.
        if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            conn.execute("UPDATE projects SET default_model='' WHERE default_model='llama3.1'")
            conn.execute("PRAGMA user_version = 1")
    start_daily()
    start_watch()
    start_reminders()

class AuthPayload(BaseModel):
    username: str
    password: str
    remember: bool = False

class AdminCreateUserPayload(BaseModel):
    username: str
    password: str
    role: str = "user"

class ProjectPayload(BaseModel):
    name: str
    default_model: str = ""
    system_prompt: str = ""
    mode_default: str = "general"

class ChatCreatePayload(BaseModel):
    title: str = "New Chat"
    project_id: int | None = None
    repository_id: int | None = None

class ChatSendPayload(BaseModel):
    content: str
    model: str | None = None
    mode: str = "general"
    attachments: list[Attachment] = []
    tools: bool = False
    tz: str = ""
    effort: str = "low"
    repository_id: int | None = None

from app.voice import router as voice_router
from app.kokoro_tts import router as kokoro_tts_router, init_tts_preferences
from app.discordbot import router as discord_router, init_discord, start_bots
from app.incognito import router as incognito_router
app.include_router(voice_router)
app.include_router(kokoro_tts_router)
app.include_router(discord_router)
app.include_router(incognito_router)
app.include_router(convert_router)
app.include_router(events_router)
app.include_router(about_router)
app.include_router(sessions_router)
app.include_router(agent_router)
app.include_router(danger_router)
app.include_router(recovery_router)
app.include_router(guide_router)
app.include_router(encyclopedia.router)
app.include_router(backup_router)
app.include_router(more_router)
app.include_router(extras_router)
app.include_router(knowledge_router)
app.include_router(features_router)
app.include_router(library_router)
app.include_router(automations_router)
app.include_router(import_router)
app.include_router(repositories_router)
app.include_router(search_router)
app.include_router(system_monitor_router)
app.include_router(notifications_router)
app.include_router(analytics_router)
app.include_router(skills_router)
app.include_router(attach_router)
app.include_router(image_router)
app.include_router(accounts_router)
from app.copilot import router as copilot_router
app.include_router(copilot_router)
from app.codefiles import router as files_router, FILE_RULES
app.include_router(files_router)
from app.hardware import limits
from app import catalog
from app.model_routes import router as models_router, selected
app.include_router(models_router)
from app.agent import suggest_from_chat
from app.knowledge import suggestions_on
from app.folders import router as folders_router, init_folders
app.include_router(folders_router)
from app import reference
from app.phone_access import router as phone_router
app.include_router(phone_router)
from app.link import router as link_router
app.include_router(link_router)
from app.sync import router as sync_router, PATHS as QUIET_PATHS, quiet_log
app.include_router(sync_router)

@app.on_event("startup")
async def on_bots() -> None:
    await start_bots()

@app.on_event("startup")
async def on_service_watch() -> None:
    app.state.service_watch = asyncio.create_task(watch_services())

@app.on_event("startup")
async def on_automation_worker() -> None:
    start_automation_worker()

@app.on_event("shutdown")
async def stop_automation_background_worker() -> None:
    stop_automation_worker()

@app.get("/")
def index():
    index_file = WEB_DIST_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend build missing (web/dist/index.html)")
    return FileResponse(index_file)

@app.get("/api/health")
def health():
    return {"status": "ok", "app": "eshu"}

@app.post("/api/auth/register")
def register(payload: AdminCreateUserPayload, admin_id: int = Depends(require_admin)):
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Use at least 8 characters")
    role = payload.role if payload.role in ("user", "admin") else "user"
    with get_conn() as conn:
        name = payload.username.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Enter a username")
        existing = conn.execute("SELECT id FROM users WHERE lower(username) = lower(?)", (name,)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Username already exists")
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (name, hash_password(payload.password), role),
        )
        user_id = cur.lastrowid
        audit_log(conn, admin_id, f"created a {role} account for", name)
    return {"user_id": user_id, "username": name, "role": role}

@app.post("/api/auth/login")
def login(payload: AuthPayload, request: Request, response: Response):
    key = (request.client.host if request.client else "", payload.username.lower())
    anywhere = ("*", key[1])  # a ceiling for one name, however the address is reported
    if throttled(key) or throttled(anywhere, 20):
        raise HTTPException(status_code=429, detail="Too many attempts. Wait 5 minutes and try again.")
    with get_conn() as conn:
        user = conn.execute(
            "SELECT id, password_hash, role FROM users WHERE username = ?",
            (payload.username,),
        ).fetchone()
    where = source_of(request)
    if not user or not verify_password(payload.password, user["password_hash"]):
        failed(key)
        failed(anywhere)
        with get_conn() as conn:
            # Only real account names are recorded, in case a password was typed in the name box.
            log_named(conn, payload.username if user else "Unknown name", "failed to sign in", where)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    succeeded(key)
    succeeded(anywhere)
    create_session(user["id"], response, request, payload.remember)
    with get_conn() as conn:
        audit_log(conn, user["id"], "signed in", where)
    return {"user_id": user["id"], "username": payload.username, "role": user["role"]}

@app.get("/api/auth/me")
def me(user_id: int = Depends(require_user)):
    with get_conn() as conn:
        user = conn.execute("SELECT id, username, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return dict(user)

@app.post("/api/auth/logout")
def logout(response: Response, eshu_session: str | None = Cookie(default=None)):
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (eshu_session or "",))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}

@app.get("/api/models")
async def models(user_id: int = Depends(require_user)):
    try:
        found = await asyncio.to_thread(catalog.installed)
        return {"models": [m["name"] for m in found if m["chat"]], "selected": selected(user_id, found)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")

@app.get("/api/projects")
def get_projects(user_id: int = Depends(require_user)):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM projects WHERE user_id = ? ORDER BY id DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]

@app.post("/api/projects")
def create_project(payload: ProjectPayload, user_id: int = Depends(require_user)):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO projects (user_id, name, default_model, system_prompt, mode_default) VALUES (?, ?, ?, ?, ?)",
            (user_id, payload.name, payload.default_model, payload.system_prompt, payload.mode_default),
        )
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (cur.lastrowid,)).fetchone()
    result = dict(row)
    from app.automations import emit_event
    emit_event(user_id, "project_created", {"project_id": result["id"], "project_name": result["name"]}, f"project-created:{result['id']}")
    return result

@app.get("/api/chats")
def get_chats(project_id: int | None = None, user_id: int = Depends(require_user)):
    with get_conn() as conn:
        if project_id is not None:
            rows = conn.execute(
                "SELECT * FROM chats WHERE user_id = ? AND project_id = ? ORDER BY created_at DESC, id DESC",
                (user_id, project_id),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM chats WHERE user_id = ? ORDER BY created_at DESC, id DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]

@app.post("/api/chats")
def create_chat(payload: ChatCreatePayload, user_id: int = Depends(require_user)):
    with get_conn() as conn:
        if payload.project_id is not None:
            own(conn, "projects", payload.project_id, user_id)
        if payload.repository_id is not None:
            if not conn.execute("SELECT 1 FROM repositories WHERE id=? AND user_id=?", (payload.repository_id, user_id)).fetchone():
                raise HTTPException(status_code=404, detail="Repository not found")
        cur = conn.execute(
            "INSERT INTO chats (user_id, project_id, title, repository_id) VALUES (?, ?, ?, ?)",
            (user_id, payload.project_id, payload.title, payload.repository_id),
        )
        row = conn.execute("SELECT * FROM chats WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


class ChatRepositoryPayload(BaseModel):
    repository_id: int | None = None

@app.post("/api/chats/{chat_id}/repository")
def set_chat_repository(chat_id: int, payload: ChatRepositoryPayload, user_id: int = Depends(require_user)):
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?", (chat_id, user_id)).fetchone():
            raise HTTPException(status_code=404, detail="Chat not found")
        if payload.repository_id is not None and not conn.execute("SELECT 1 FROM repositories WHERE id=? AND user_id=?", (payload.repository_id, user_id)).fetchone():
            raise HTTPException(status_code=404, detail="Repository not found")
        current = conn.execute("SELECT repository_id FROM chats WHERE id=? AND user_id=?", (chat_id, user_id)).fetchone()["repository_id"]
        if current != payload.repository_id and conn.execute("SELECT 1 FROM messages WHERE chat_id=? LIMIT 1", (chat_id,)).fetchone():
            raise HTTPException(status_code=409, detail="Start a new Code Copilot conversation when changing repositories to keep source context isolated.")
        conn.execute("UPDATE chats SET repository_id=? WHERE id=? AND user_id=?", (payload.repository_id, chat_id, user_id))
    return {"ok": True, "repository_id": payload.repository_id}

@app.get("/api/chats/{chat_id}/messages")
def get_messages(chat_id: int, user_id: int = Depends(require_user)):
    with get_conn() as conn:
        chat = conn.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user_id)).fetchone()
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")
        rows = conn.execute("SELECT * FROM messages WHERE chat_id = ? ORDER BY id ASC", (chat_id,)).fetchall()
    return [footers.clean_message(r) for r in rows]

@app.post("/api/chats/{chat_id}/stream")
async def chat_stream(chat_id: int, payload: ChatSendPayload, user_id: int = Depends(require_user)):
    saved = check(payload.attachments)
    # Code Copilot may rewrite attached files, so they must fit this computer's model in full.
    code_budget = int(limits()["context"] * 1.6) if payload.mode == "debug" else None
    if code_budget:
        texts = [a.data for a in payload.attachments if a.kind == "text" and not a.name.lower().endswith(".zip")]
        if sum(map(len, texts)) > code_budget or any(t.startswith("[Summary of a long document]") for t in texts):
            raise HTTPException(413, f"Those files are too large for this computer's model to rewrite (about {code_budget:,} characters). Attach fewer or smaller files.")
    started, stats = time.monotonic(), {}
    STATS.set(stats)
    EFFORT.set(payload.effort if payload.effort in ("low", "medium", "high") else "low")
    with get_conn() as conn:
        chat = conn.execute("SELECT * FROM chats WHERE id = ? AND user_id = ?", (chat_id, user_id)).fetchone()
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")
        repository_id = chat["repository_id"]
        if "repository_id" in payload.model_fields_set:
            requested_repository = payload.repository_id
            if requested_repository is not None and not conn.execute("SELECT 1 FROM repositories WHERE id=? AND user_id=?", (requested_repository, user_id)).fetchone():
                raise HTTPException(status_code=404, detail="Repository not found")
            if requested_repository != repository_id:
                prior_messages = conn.execute("SELECT COUNT(*) FROM messages WHERE chat_id=?", (chat_id,)).fetchone()[0]
                if prior_messages:
                    raise HTTPException(status_code=409, detail="Start a new Code Copilot conversation when changing repositories. This keeps repository sources isolated from earlier chat history.")
                repository_id = requested_repository
                conn.execute("UPDATE chats SET repository_id=? WHERE id=? AND user_id=?", (repository_id, chat_id, user_id))
        conn.execute("UPDATE chats SET mode=? WHERE id=?", (payload.mode, chat_id))
        conn.execute("INSERT INTO messages (chat_id, role, content, attachments) VALUES (?, 'user', ?, ?)", (chat_id, payload.content, saved))

        project_prompt = ""
        preferred = ""
        if chat["project_id"]:
            proj = conn.execute("SELECT * FROM projects WHERE id = ? AND user_id = ?", (chat["project_id"], user_id)).fetchone()
            if proj:
                project_prompt = proj["system_prompt"] or ""
                preferred = proj["default_model"] or ""

        history = conn.execute(
            "SELECT role, content, attachments FROM messages WHERE chat_id = ? ORDER BY id ASC",
            (chat_id,),
        ).fetchall()
        history = [footers.clean_message(r) for r in history]

    model, why = payload.model, ""
    if not model and preferred:
        try:
            model, why = (preferred, "project default") if preferred in await list_models() else (None, "")
        except Exception:
            model = None
    if not model:
        # Attached code goes to the coding model, whatever the screen.
        model, why = await route("debug" if has_zip(history) else payload.mode,
                                 [r["content"] for r in history if r["role"] == "user"],
                                 EFFORT.get(), payload.tools and payload.mode not in ("journal", "humanize", "research"))

    if any(r["attachments"] and '"kind": "image"' in r["attachments"] for r in history):
        seeing = await vision_model(model)
        if seeing != model:
            model, why = seeing, "reads images"

    if payload.mode == "journal":
        skill_blocks = []
    else:
        skill_blocks = await asyncio.to_thread(relevant_skill_blocks_for_user, user_id, payload.content)
    system_msg = build_system_prompt(project_prompt, payload.mode, skill_blocks)
    def gather() -> tuple[str, list[dict]]:
        # A rewrite works from the pasted text alone, so nothing personal slips into it.
        if payload.mode in ("journal", "humanize"):
            return "", []
        if repository_id is not None:
            # Repository Analysis mode is source-isolated: don't add unrelated personal memories,
            # notes, or previous conversations to a codebase-grounded request.
            repo_text, repo_sources = retrieve_repository_context(user_id, repository_id, payload.content)
            return repo_text, repo_sources
        knowledge = retrieve_knowledge(
            user_id, payload.content, project_id=chat["project_id"], chat_id=chat_id, mode=payload.mode
        )
        return upcoming(user_id) + knowledge["text"], knowledge["sources"]

    context, knowledge_sources = await asyncio.to_thread(gather)
    if repository_id is not None and payload.mode != "journal":
        # Repository excerpts can occupy a larger, bounded source window than ordinary chat.
        NUM_CTX.set(16_384)
        system_msg += ("\n\nREPOSITORY ANALYSIS MODE IS ACTIVE. The uploaded repository is the source of truth. "
                       "The REPOSITORY-WIDE ARCHITECTURE INVENTORY contains the indexed file-path map and static service/route/import findings for broad architecture questions. "
                       "Do not tell the user to upload the repository again when this inventory or SOURCE blocks are present. "
                       "If no SOURCE blocks were supplied, do not make repository-specific claims; say the indexed evidence did not establish an answer. "
                       "Do not use unrelated saved memories or prior assistant claims as evidence. "
                       "Cite technical claims with exact repository paths and line ranges as `path/to/file:L12-L34`. "
                       "If a needed file is not present in the supplied excerpts, say that you have not inspected it.")
    # Source labels are surfaced under the response and stored as message metadata.
    used = [] if payload.mode in ("journal", "research") else list(dict.fromkeys(
        source["title"] for source in knowledge_sources))
    display_sources = compact_repository_sources(knowledge_sources) if repository_id is not None else knowledge_sources
    repository_user_context = context if repository_id is not None else None
    if repository_id is None:
        system_msg += context
    if repository_id is None and payload.mode not in ("journal", "humanize", "research"):
        manual = await asyncio.to_thread(guide_context, user_id, payload.content)
        system_msg += manual
        # Code questions use the coding reference instead.
        if not manual and payload.mode == "general" and not reference.languages_in(payload.content):
            system_msg += await asyncio.to_thread(encyclopedia.context_for, payload.content)
    if used and repository_id is None:
        system_msg += "\n\nWhen you rely on a document, note or chat above, cite it as [name: \"exact words copied from it\"]."
    if code_budget:
        system_msg += FILE_RULES
        names = [n for r in history for n in re.findall(r'"name":\s*"([^"]+)"', r["attachments"] or "")]
        system_msg += await asyncio.to_thread(reference.context_for, payload.content, names,
                                              min(3500, limits()["context"] // 2))
        if has_zip(history) or any(r["attachments"] for r in history):
            NUM_CTX.set(limits()["context"])
    ollama_messages, trimmed = build_messages(system_msg, history, extra_user_context=repository_user_context,
                                              code_budget=code_budget if has_zip(history) else None)

    async def event_generator():
        chunks: list[str] = []
        error = None
        info: dict = {}
        try:
            yield f"data: {json.dumps({'model': model, 'why': why, 'trimmed': trimmed, 'knowledge_sources': display_sources, 'repository_id': repository_id})}\n\n"
            calendar_reply = None
            if payload.mode not in ("journal", "research", "humanize") and repository_id is None:
                calendar_reply = await asyncio.to_thread(calendar_chat.handle, user_id, history, payload.tz)
            if calendar_reply:
                async def answer():
                    yield calendar_reply
                stream = answer()
            elif payload.mode == "research":
                stream = research(model, ollama_messages, guidance=guidance(project_prompt, skill_blocks))
            elif payload.tools and payload.mode not in ("journal", "humanize"):
                stream = chat_with_tools(user_id, model, ollama_messages, payload.tz, chat_id)
            else:
                stream = stream_chat(model, ollama_messages)
            if not calendar_reply:
                stream = in_turn(user_id, model, stream, stats)
            async with aclosing(stream):  # so that Stop lets the next person in line start right away
                async for delta in stream:
                    if isinstance(delta, dict):
                        yield f"data: {json.dumps(delta)}\n\n"
                        continue
                    chunks.append(delta)
                    yield f"data: {json.dumps({'delta': delta})}\n\n"
            if chunks and not calendar_reply:
                # What shaped the reply is sent beside it, so it isn't read aloud, copied or fed back.
                notes = used_footer(skill_blocks)
                if used and repository_id is None:
                    notes += check_quotes("".join(chunks), context)
                info.update(footers.split(notes)[1])
                if info:
                    yield f"data: {json.dumps({'meta': info})}\n\n"
                if used and repository_id is not None:
                    warnings = verify_repository_citations("".join(chunks), knowledge_sources)
                    source_lines = "\n".join(f"- `{item['title']}:L{item['line_start']}-L{item['line_end']}`" for item in display_sources)
                    footer = "\n\n**Repository files supplied to this answer:**\n" + source_lines
                    if warnings:
                        footer += "\n\n**Citation check:** " + " ".join(warnings)
                    else:
                        footer += "\n\n*Citation check: every file-and-line citation matched an excerpt supplied to the model.*"
                    chunks.append(footer)
                    yield f"data: {json.dumps({'delta': footer})}\n\n"
        except Exception as exc:
            error = str(exc)[:200]
            yield f"data: {json.dumps({'error': f'Model request failed: {exc}'})}\n\n"
        finally:
            # One line per turn. No message text is logged.
            # Keeps partial replies if the model fails or the tab closes.
            try:
                record_model_turn(user_id, model, payload.mode, (time.monotonic() - started - stats.get("waited", 0)) * 1000, stats, error is None)
            except Exception:
                pass
            if chunks:
                with get_conn() as conn:
                    conn.execute(
                        "INSERT INTO messages (chat_id, role, content, model, meta_json) VALUES (?, 'assistant', ?, ?, ?)",
                        (chat_id, "".join(chunks), model,
                         json.dumps({**info, **({"why": why} if why else {}), **({"knowledge_sources": display_sources} if display_sources else {})}, ensure_ascii=False)),
                    )
            if chunks and error is None and payload.mode not in ("journal", "research", "humanize") and suggestions_on(user_id):
                # After the reply, so it never slows the answer down
                asyncio.get_running_loop().run_in_executor(None, suggest_from_chat, user_id, payload.content)
            try:
                path = BASE_DATA_DIR / "traces.jsonl"
                if path.exists() and path.stat().st_size > 5_000_000:
                    path.replace(path.with_suffix(".old.jsonl"))
                with open(BASE_DATA_DIR / "traces.jsonl", "a") as log:
                    log.write(json.dumps({"at": int(time.time()), "user": user_id, "model": model, "mode": payload.mode,
                        "seconds": round(time.monotonic() - started, 2), "context": used, "error": error, **stats}) + "\n")
            except OSError:
                pass
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not found")
    # Only serve files that really sit inside the web build.
    candidate = (WEB_DIST_DIR / full_path).resolve()
    if candidate.is_relative_to(WEB_DIST_DIR.resolve()) and candidate.is_file():
        return FileResponse(candidate)
    index_file = WEB_DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="Not found")