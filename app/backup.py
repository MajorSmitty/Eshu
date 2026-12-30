import csv, io, json, os, re, shutil, sqlite3, sys, threading, time, zipfile
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel
from app.auth import require_admin, require_user, verify_password
from app.config import BASE_DATA_DIR, DATABASE_PATH, MAX_UPLOAD_BYTES
from app.db import get_conn, init_db
from app.features import init_features, check_upload_size
from app.security import failed, succeeded, throttled

router = APIRouter(prefix="/api")
DEFAULT_FOLDER = BASE_DATA_DIR / "backups"
SETTINGS_FILE = BASE_DATA_DIR / "backup_settings.json"  # outside the database, so a restore can't undo it
LIMIT = min(MAX_UPLOAD_BYTES, 250 * 1024 * 1024)
NAME = re.compile(r"eshu-\d{4}-\d{2}-\d{2}-\d{6}\.db")  # only files Eshu made are ever listed or removed
HOURS, KEEP_CHOICES = (6, 24, 168), (7, 14, 30, 60)
AUDIT_LIMIT = 5000
_busy = threading.Lock()

def init_backups() -> None:
    with get_conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP, actor TEXT, action TEXT, target TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS user_activity (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, last_seen TEXT)")

def username(c, user_id: int) -> str:
    row = c.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
    return row[0] if row else f"#{user_id}"

def log_named(c, actor: str, action: str, target: str = "") -> None:
    c.execute("INSERT INTO audit (actor, action, target) VALUES (?,?,?)", (actor, action, target))
    c.execute("DELETE FROM audit WHERE id <= (SELECT MAX(id) FROM audit) - ?", (AUDIT_LIMIT,))

def log(c, user_id: int, action: str, target: str = "") -> None:
    log_named(c, username(c, user_id), action, target)

# ---- whole-database snapshots (admin) ----
def settings() -> dict:
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {"folder": str(saved.get("folder") or ""),
            "hours": saved.get("hours") if saved.get("hours") in HOURS else 24,
            "keep": saved.get("keep") if saved.get("keep") in KEEP_CHOICES else 7}

def chosen_folder() -> Path:
    return Path(settings()["folder"] or DEFAULT_FOLDER)

def folders() -> list[Path]:
    """The chosen folder, plus the default one that is used when it can't be reached."""
    chosen = chosen_folder()
    return [chosen] if chosen == DEFAULT_FOLDER else [chosen, DEFAULT_FOLDER]

def files_in(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.glob("eshu-*.db") if NAME.fullmatch(p.name) and p.is_file()]
    except OSError:
        return []

def all_backups() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for folder in folders():
        for path in files_in(folder):
            found.setdefault(path.name, path)
    return found

def made_at(name: str) -> datetime:
    return datetime.strptime(name, "eshu-%Y-%m-%d-%H%M%S.db").replace(tzinfo=timezone.utc)

def _write(folder: Path, name: str) -> None:
    part = folder / (name + ".part")
    src = sqlite3.connect(DATABASE_PATH)
    dst = None
    try:
        dst = sqlite3.connect(part)
        src.backup(dst)
        dst.close()
        dst = None
        part.replace(folder / name)
    finally:
        src.close()
        if dst:
            dst.close()
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass

def _admins() -> list[int]:
    with get_conn() as c:
        return [r[0] for r in c.execute("SELECT id FROM users WHERE role='admin'")]

def _tell_admins(category: str, title: str, body: str) -> None:
    try:
        from app.notifications import create_notification
        for admin_id in _admins():
            create_notification(admin_id, category, title, body, "/?settings=backups")
    except Exception:
        print("Backup notification failed")

def snapshot(prune: bool = True) -> tuple[str, bool]:
    """Returns the file name, and whether the default folder had to stand in for the chosen one."""
    with _busy:
        name = f"eshu-{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}.db"
        folder, fell_back = chosen_folder(), False
        if folder != DEFAULT_FOLDER:
            try:
                # A missing folder usually means an unplugged drive, so it isn't recreated.
                if not folder.is_dir():
                    raise OSError("missing")
                _write(folder, name)
            except (OSError, sqlite3.Error):
                folder, fell_back = DEFAULT_FOLDER, True
        if folder == DEFAULT_FOLDER:
            folder.mkdir(parents=True, exist_ok=True)
            _write(folder, name)
        if prune:
            for old in sorted(files_in(folder), key=lambda p: p.name)[:-settings()["keep"]]:
                old.unlink(missing_ok=True)
    if fell_back:
        _tell_admins("backup_failure", "Backup folder unavailable", "The backup was saved to the default folder instead.")
    return name, fell_back

def due() -> bool:
    names = list(all_backups())
    if not names:
        return True
    return (datetime.now(timezone.utc) - made_at(max(names))).total_seconds() >= settings()["hours"] * 3600 - 300

def daily() -> None:
    while True:
        try:
            if due():
                name, fell_back = snapshot()
                if not fell_back:
                    _tell_admins("backup_success", "Automatic backup completed", name)
        except (OSError, sqlite3.Error) as exc:
            print(f"Automatic backup failed: {exc}")
            _tell_admins("backup_failure", "Automatic backup failed", type(exc).__name__)
        time.sleep(900)

def start_daily() -> None:
    threading.Thread(target=daily, daemon=True).start()

def delete_all_backups() -> None:
    """For factory reset. Removes Eshu's own files and nothing else in the folder."""
    for folder in folders():
        for path in [*files_in(folder), *[p for p in folder.glob("eshu-*.db.part")]]:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

def _state() -> dict:
    chosen = chosen_folder()
    items = sorted(all_backups().items(), reverse=True)
    result = []
    for name, path in items:
        try:
            result.append({"name": name, "size": path.stat().st_size, "made": made_at(name).isoformat(),
                           "in_default": path.parent == DEFAULT_FOLDER and chosen != DEFAULT_FOLDER})
        except (OSError, ValueError):
            continue
    return {**settings(), "path": str(chosen), "default_path": str(DEFAULT_FOLDER),
            "is_default": chosen == DEFAULT_FOLDER, "available": chosen == DEFAULT_FOLDER or chosen.is_dir(),
            "items": result}

def _check_password(admin: int, password: str) -> str:
    key = ("restore", str(admin))
    if throttled(key):
        raise HTTPException(429, "Too many attempts. Wait 5 minutes and try again.")
    with get_conn() as c:
        hashed = c.execute("SELECT password_hash FROM users WHERE id=?", (admin,)).fetchone()[0]
        who = username(c, admin)
    if not verify_password(password, hashed):
        failed(key)
        raise HTTPException(403, "Wrong password")
    succeeded(key)
    return who

def _find(name: str) -> Path:
    path = all_backups().get(name)
    if not path:
        raise HTTPException(404, "Backup not found")
    return path

@router.get("/backups")
def backups(admin: int = Depends(require_admin)):
    return _state()

@router.post("/backups")
def back_up_now(admin: int = Depends(require_admin)):
    try:
        name, fell_back = snapshot()
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, f"The backup failed: {type(exc).__name__}. Check the disk has free space.") from exc
    with get_conn() as c:
        log(c, admin, "created a backup", name)
    return {"name": name, "fell_back": fell_back}

class Schedule(BaseModel):
    hours: int
    keep: int

def _save_settings(value: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(value), encoding="utf-8")

@router.post("/backups/schedule")
def set_schedule(body: Schedule, admin: int = Depends(require_admin)):
    if body.hours not in HOURS or body.keep not in KEEP_CHOICES:
        raise HTTPException(400, "Choose one of the listed options")
    _save_settings({**settings(), "hours": body.hours, "keep": body.keep})
    with get_conn() as c:
        log(c, admin, "changed the backup schedule to", f"every {body.hours} hours, keeping {body.keep}")
    return _state()

class Folder(BaseModel):
    path: str = ""  # empty means the default folder
    move: bool = False

@router.post("/backups/folder")
def set_folder(body: Folder, admin: int = Depends(require_admin)):
    text = body.path.strip()
    new = Path(text) if text else DEFAULT_FOLDER
    if text:
        if not new.is_absolute() or not new.is_dir():
            raise HTTPException(400, "Choose a folder that exists on this computer")
        probe = new / ".eshu-write-test"
        try:
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError:
            raise HTTPException(400, "Eshu can't save files in that folder. Choose another.")
    old, moved, stuck = chosen_folder(), 0, 0
    with _busy:
        if new == DEFAULT_FOLDER:
            new.mkdir(parents=True, exist_ok=True)
        _save_settings({**settings(), "folder": "" if new == DEFAULT_FOLDER else str(new)})
        if body.move and new.resolve() != old.resolve():
            for path in files_in(old):
                try:
                    if not (new / path.name).exists():
                        shutil.move(str(path), str(new / path.name))
                        moved += 1
                except OSError:
                    stuck += 1
    with get_conn() as c:
        log(c, admin, "changed the backup folder to", str(new))
    return {**_state(), "moved": moved, "stuck": stuck}

@router.post("/backups/open")
def open_folder(admin: int = Depends(require_admin)):
    if sys.platform != "win32":
        raise HTTPException(400, "This only works on the Windows computer running Eshu.")
    folder = chosen_folder()
    if folder == DEFAULT_FOLDER:
        folder.mkdir(parents=True, exist_ok=True)
    if not folder.is_dir():
        raise HTTPException(404, "That folder can't be reached right now.")
    os.startfile(folder)
    return {"ok": True}

class Restore(BaseModel):
    name: str
    password: str

@router.post("/backups/delete")
def delete_backup(body: Restore, admin: int = Depends(require_admin)):
    _check_password(admin, body.password)
    _find(body.name).unlink(missing_ok=True)
    with get_conn() as c:
        log(c, admin, "deleted a backup", body.name)
    return _state()

@router.post("/backups/restore")
def restore_snapshot(body: Restore, admin: int = Depends(require_admin)):
    who = _check_password(admin, body.password)
    path = _find(body.name)
    with get_conn() as c:
        history = [tuple(r) for r in c.execute("SELECT at, actor, action, target FROM audit ORDER BY id")]
    snapshot(prune=False)  # so this restore can itself be undone
    src, dst = sqlite3.connect(path), sqlite3.connect(DATABASE_PATH)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    init_db()
    from app.auth import init_sessions
    init_sessions()
    init_features()
    from app.library import init_library
    init_library()
    from app.knowledge import init_knowledge
    init_knowledge()
    init_backups()
    from app.more import init_more
    init_more()
    from app.discordbot import init_discord
    from app.kokoro_tts import init_tts_preferences
    init_discord()
    init_tts_preferences()
    from app.automations import init_automations
    init_automations()
    from app.import_manager import init_import_manager
    init_import_manager()
    from app.repositories import init_repository_intelligence
    init_repository_intelligence()
    with get_conn() as c:
        # The log is never rolled back, and old sign-ins are not revived.
        c.execute("DELETE FROM audit")
        c.executemany("INSERT INTO audit (at, actor, action, target) VALUES (?,?,?,?)", history)
        c.execute("INSERT INTO audit (actor, action, target) VALUES (?, 'restored a backup', ?)", (who, body.name))
        c.execute("DELETE FROM sessions")
        c.execute("DELETE FROM linked_devices")  # or one that was unlinked since would work again
    return {"ok": True}

def kind(action: str) -> str:
    if "sign" in action and ("signed in" in action or "sign in" in action or "signed out" in action):
        return "Sign-ins"
    if "linked the device" in action:
        return "Sign-ins"
    if "backup" in action:
        return "Backups"
    if "account" in action or "password" in action or "data of" in action or "role" in action:
        return "Accounts"
    return "Settings"

def _audit_rows() -> list[dict]:
    with get_conn() as c:
        return [{**dict(r), "kind": kind(r["action"])} for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (AUDIT_LIMIT,))]

@router.get("/audit")
def audit(admin: int = Depends(require_admin)):
    return _audit_rows()

@router.get("/audit.csv")
def audit_csv(admin: int = Depends(require_admin)):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["When (UTC)", "Who", "Action", "Details", "Type"])
    for r in _audit_rows():
        cells = [r["at"], r["actor"], r["action"], r["target"], r["kind"]]
        # A leading = + - or @ would run as a formula in a spreadsheet.
        writer.writerow(["'" + v if str(v).startswith(("=", "+", "-", "@")) else v for v in cells])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="eshu-activity.csv"'})

# ---- one user's own export, merged back in ----
def add(c, table: str, row: dict, match: tuple | None = None) -> tuple[int, bool]:
    """Insert a row unless the same one exists. Only real column names are used."""
    columns = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    row = {k: v for k, v in row.items() if k in columns and k != "id"}
    keys = [k for k in (match or row) if k in row]
    found = c.execute(f"SELECT rowid FROM {table} WHERE " + " AND ".join(f"{k} IS ?" for k in keys),
                      [row[k] for k in keys]).fetchone()
    if found:
        return found[0], False
    marks = ",".join("?" * len(row))
    return c.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({marks})", list(row.values())).lastrowid, True

@router.post("/restore")
def restore_mine(file: UploadFile = File(...), uid: int = Depends(require_user)):
    # Use Starlette's spooled upload file directly; don't copy a large backup ZIP into RAM.
    check_upload_size(file, LIMIT)
    file.file.seek(0)
    added = 0
    try:
        with zipfile.ZipFile(file.file) as z, get_conn() as c:
            infos = z.infolist()
            if len(infos) > 50_000 or sum(i.file_size for i in infos) > LIMIT * 3:
                raise HTTPException(413, "Backup is too large after archive expansion")
            if any(i.file_size > 150 * 1024 * 1024 for i in infos if i.filename.lower().endswith(".json")):
                raise HTTPException(413, "A backup data file is too large to restore safely")
            names = {info.filename for info in infos}
            load = lambda n: json.loads(z.read(f"{n}.json")) if f"{n}.json" in names else []
            projects, chats, repositories = {}, {}, {}
            for r in load("projects"):
                projects[r["id"]], new = add(c, "projects", {**r, "user_id": uid})
                added += new
            for r in load("repositories"):
                new_id, new = add(c, "repositories", {**r, "user_id": uid, "project_id": projects.get(r.get("project_id")) if r.get("project_id") else None},
                                  ("user_id", "name", "archive_name", "created_at"))
                repositories[r["id"]] = new_id
                added += new
            for r in load("chats"):
                chats[r["id"]], new = add(c, "chats", {**r, "user_id": uid, "project_id": projects.get(r.get("project_id")),
                    "repository_id": repositories.get(r.get("repository_id")) if r.get("repository_id") else None},
                    ("user_id", "title", "created_at", "external_id", "source_provider"))
                added += new
            repository_file_map = {}
            for r in load("repository_files"):
                mapped_repo = repositories.get(r.get("repository_id"))
                if mapped_repo:
                    new_file_id, was_added = add(c, "repository_files", {**r, "repository_id": mapped_repo, "user_id": uid},
                                                 ("repository_id", "path"))
                    repository_file_map[r.get("id")] = new_file_id
                    added += was_added
            for r in load("repository_analysis_runs"):
                mapped_repo = repositories.get(r.get("repository_id"))
                if mapped_repo:
                    try:
                        source_rows = json.loads(r.get("sources_json") or "[]")
                        for source_row in source_rows:
                            if source_row.get("id") in repository_file_map:
                                source_row["id"] = repository_file_map[source_row["id"]]
                        r = {**r, "sources_json": json.dumps(source_rows, ensure_ascii=False)}
                    except (ValueError, TypeError):
                        r = {**r, "sources_json": "[]"}
                    added += add(c, "repository_analysis_runs", {**r, "repository_id": mapped_repo, "user_id": uid},
                                 ("repository_id", "question", "created_at"))[1]
            for r in load("messages"):
                if r["chat_id"] in chats:
                    added += add(c, "messages", {**r, "chat_id": chats[r["chat_id"]]},
                                 ("chat_id", "role", "content", "created_at"))[1]
            # Collections must be restored before files so folder references can be remapped
            # safely to IDs in this account's database.
            collections = {}
            for r in load("library_collections"):
                new_id, new = add(c, "library_collections", {**r, "user_id": uid}, ("user_id", "name"))
                collections[r["id"]] = new_id
                added += new
            for table in ("notes", "documents", "skills", "facts", "events", "prompts", "todos", "import_history"):
                for r in load(table):
                    extra = {"project_id": projects.get(r["project_id"])} if "project_id" in r else {}
                    added += add(c, table, {**r, **extra, "user_id": uid})[1]
            for r in load("library_files"):
                mapped_collection = collections.get(r.get("collection_id")) if r.get("collection_id") else None
                file_id, new = add(c, "library_files", {**r, "user_id": uid, "collection_id": mapped_collection},
                                   ("user_id", "content_hash"))
                # A merge restore also restores the file's folder placement, including Unfiled.
                if not new:
                    c.execute("UPDATE library_files SET collection_id=? WHERE id=? AND user_id=?",
                              (mapped_collection, file_id, uid))
                added += new
            pictures = {}
            for r in load("pictures"):
                try:
                    image_info = z.getinfo(r["file"])
                    if image_info.file_size > 15 * 1024 * 1024:
                        continue
                    stem, kind = r["file"].split("/")[-1].rsplit(".", 1)
                    if kind.lower() not in {"png", "jpg", "jpeg", "webp"}:
                        continue
                    picture_data = z.read(r["file"])
                    pictures[int(stem)], new = add(c, "pictures", {
                        "user_id": uid, "parent_id": pictures.get(r.get("parent_id")), "prompt": r.get("prompt"),
                        "mime": f"image/{kind.lower()}", "data": picture_data, "created_at": r.get("created_at")},
                        ("user_id", "created_at", "data"))
                    added += new
                except (KeyError, ValueError, zipfile.BadZipFile):
                    continue
            # Restore Discord conversation history with remapped IDs. Bot tokens are never part of exports.
            discord_conversations = {}
            for r in load("discord_conversations"):
                new_id, new = add(c, "discord_conversations", {
                    **r, "owner_id": uid,
                    # Project selections belong to the restored user's remapped project IDs.
                    "project_id": projects.get(r.get("project_id")) if r.get("project_id") else None,
                }, ("owner_id", "discord_user_id", "channel_id"))
                discord_conversations[r["id"]] = new_id
                added += new
            for r in load("discord_messages"):
                mapped_id = discord_conversations.get(r.get("conversation_id"))
                if mapped_id:
                    added += add(c, "discord_messages", {
                        **r, "conversation_id": mapped_id,
                    }, ("conversation_id", "role", "content", "created_at"))[1]
            automation_map = {}
            for r in load("automations"):
                step_list = r.get("steps", "[]")
                try:
                    parsed_steps = json.loads(step_list) if isinstance(step_list, str) else step_list
                    for step in parsed_steps:
                        if step.get("project_id"):
                            step["project_id"] = projects.get(step["project_id"])
                    r = {**r, "steps": json.dumps(parsed_steps, ensure_ascii=False)}
                except (ValueError, TypeError):
                    r = {**r, "steps": "[]"}
                new_id, new = add(c, "automations", {**r, "user_id": uid}, ("user_id", "name", "created_at"))
                automation_map[r["id"]] = new_id
                added += new
            for r in load("automation_runs"):
                mapped_automation = automation_map.get(r.get("automation_id"))
                if mapped_automation:
                    run_row = {**r, "automation_id": mapped_automation, "user_id": uid}
                    if run_row.get("status") == "running":
                        run_row["status"] = "failed"
                        run_row["error"] = "Interrupted by backup restore; retry this run if needed."
                    added += add(c, "automation_runs", run_row, ("automation_id", "idempotency_key"))[1]
            for r in load("knowledge_settings"):
                c.execute("""INSERT INTO knowledge_settings
                    (user_id,enabled,use_memories,use_notes,use_project_docs,use_library_files,use_chat_history,max_results,min_score)
                    VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
                    enabled=excluded.enabled,use_memories=excluded.use_memories,use_notes=excluded.use_notes,
                    use_project_docs=excluded.use_project_docs,use_library_files=excluded.use_library_files,
                    use_chat_history=excluded.use_chat_history,max_results=excluded.max_results,
                    min_score=excluded.min_score,updated_at=CURRENT_TIMESTAMP""",
                    (uid, int(bool(r.get("enabled", 1))), int(bool(r.get("use_memories", 1))),
                     int(bool(r.get("use_notes", 1))), int(bool(r.get("use_project_docs", 1))),
                     int(bool(r.get("use_library_files", 1))), int(bool(r.get("use_chat_history", 1))), max(2, min(16, int(r.get("max_results", 8)))),
                     max(0.0, min(0.8, float(r.get("min_score", 0.1))))))
                added += 1
            for r in load("tts_preferences"):
                c.execute("""INSERT INTO tts_preferences (user_id, voice, speed, auto_speak)
                    VALUES (?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET
                    voice=excluded.voice, speed=excluded.speed, auto_speak=excluded.auto_speak,
                    updated_at=CURRENT_TIMESTAMP""",
                    (uid, r.get("voice", "af_heart"), r.get("speed", 1.0), int(bool(r.get("auto_speak", False)))))
                added += 1
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, sqlite3.Error):
        raise HTTPException(400, "That isn't a readable Eshu backup")
    return {"added": added}
