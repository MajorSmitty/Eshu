import os
import sqlite3
from contextlib import contextmanager
from app.config import DATABASE_PATH

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    default_model TEXT DEFAULT 'llama3.1',
    system_prompt TEXT DEFAULT '',
    mode_default TEXT DEFAULT 'general',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    external_id TEXT,
    source_provider TEXT DEFAULT 'local',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT DEFAULT '{}',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    repo_url TEXT NOT NULL,
    ref TEXT DEFAULT 'main',
    subpath TEXT DEFAULT '',
    commit_sha TEXT NOT NULL,
    instructions TEXT NOT NULL,
    enabled INTEGER DEFAULT 1,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    description TEXT NOT NULL DEFAULT '',
    license TEXT NOT NULL DEFAULT '',
    license_file TEXT NOT NULL DEFAULT '',
    license_excerpt TEXT NOT NULL DEFAULT '',
    compatibility TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    resources_json TEXT NOT NULL DEFAULT '[]',
    skill_path TEXT NOT NULL DEFAULT '',
    scripts_present INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT,
    source_trusted_at TEXT,
    allow_browser INTEGER NOT NULL DEFAULT 1,
    allow_discord INTEGER NOT NULL DEFAULT 1,
    allow_incognito INTEGER NOT NULL DEFAULT 1
);
"""

def init_db() -> None:
    from app.auth import hash_password

    with get_conn() as conn:
        conn.executescript(SCHEMA)
        if "archived" not in [r["name"] for r in conn.execute("PRAGMA table_info(chats)")]:
            conn.execute("ALTER TABLE chats ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        # Agent Skills metadata and reference-resource migration. Existing legacy
        # installed skills are preserved and remain enabled according to their old flag.
        skill_columns = {r["name"] for r in conn.execute("PRAGMA table_info(skills)")}
        skill_migrations = {
            "description": "TEXT NOT NULL DEFAULT ''",
            "license": "TEXT NOT NULL DEFAULT ''",
            "license_file": "TEXT NOT NULL DEFAULT ''",
            "license_excerpt": "TEXT NOT NULL DEFAULT ''",
            "compatibility": "TEXT NOT NULL DEFAULT ''",
            "metadata_json": "TEXT NOT NULL DEFAULT '{}'",
            "resources_json": "TEXT NOT NULL DEFAULT '[]'",
            "skill_path": "TEXT NOT NULL DEFAULT ''",
            "scripts_present": "INTEGER NOT NULL DEFAULT 0",
            "last_checked_at": "TEXT",
            "source_trusted_at": "TEXT",
            "allow_browser": "INTEGER NOT NULL DEFAULT 1",
            "allow_discord": "INTEGER NOT NULL DEFAULT 1",
            "allow_incognito": "INTEGER NOT NULL DEFAULT 1",
        }
        for column, definition in skill_migrations.items():
            if column not in skill_columns:
                conn.execute(f"ALTER TABLE skills ADD COLUMN {column} {definition}")
        conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
            CREATE INDEX IF NOT EXISTS idx_chats_user ON chats(user_id, id);
            CREATE INDEX IF NOT EXISTS idx_chats_external ON chats(user_id, source_provider, external_id);
        """)

        # Safe migration for existing SQLite databases created before `role` existed
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        if "role" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
        if "recovery_hash" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN recovery_hash TEXT")

        # Bootstrap the first admin account if the database has no users yet
        admin_user = os.getenv("ESHU_ADMIN_USER", "").strip()
        admin_pass = os.getenv("ESHU_ADMIN_PASS", "")
        if admin_user and admin_pass:
            count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            if count == 0:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                    (admin_user, hash_password(admin_pass)),
                )

@contextmanager
def get_conn():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()