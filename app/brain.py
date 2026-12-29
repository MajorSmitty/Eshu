"""Full-text index over the user's Brain (library files), so every page of a book can be found."""
import re
import sqlite3
import threading

from app.db import get_conn

SIZE, OVERLAP = 1000, 150
_lock = threading.Lock()
STOP = set("a an and are as at be but by can could do does for from had has have how i if in into is it its me my of on "
           "or our please should so some that the their them then there these they this to us use was we were what when "
           "where which who why will with would you your about tell explain give make help want need".split())


def _passages(text: str):
    start = 0
    while start < len(text):
        end = min(start + SIZE, len(text))
        if end < len(text):  # prefer to break between paragraphs or words
            cut = max(text.rfind("\n", start + SIZE // 2, end), text.rfind(" ", start + SIZE // 2, end))
            end = cut if cut > start else end
        piece = text[start:end].strip()
        if piece:
            yield piece
        if end >= len(text):
            break
        start = end - OVERLAP


def sync() -> None:
    """Index files that are new and forget files that were deleted."""
    with _lock, get_conn() as c:
        c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS brain_index USING "
                  "fts5(body, file_id UNINDEXED, part UNINDEXED, tokenize='porter unicode61')")
        c.execute("CREATE TABLE IF NOT EXISTS brain_indexed (file_id INTEGER PRIMARY KEY, parts INTEGER NOT NULL)")
        for (file_id,) in c.execute("SELECT file_id FROM brain_indexed WHERE file_id NOT IN "
                                    "(SELECT id FROM library_files)").fetchall():
            c.execute("DELETE FROM brain_index WHERE file_id=?", (file_id,))
            c.execute("DELETE FROM brain_indexed WHERE file_id=?", (file_id,))
        for (file_id,) in c.execute("SELECT id FROM library_files WHERE id NOT IN "
                                    "(SELECT file_id FROM brain_indexed)").fetchall():
            text = c.execute("SELECT content FROM library_files WHERE id=?", (file_id,)).fetchone()[0] or ""
            parts = list(_passages(text))
            c.executemany("INSERT INTO brain_index (body,file_id,part) VALUES (?,?,?)",
                          [(body, file_id, n) for n, body in enumerate(parts, 1)])
            c.execute("INSERT INTO brain_indexed VALUES (?,?)", (file_id, len(parts)))


def search(user_id: int, question: str, limit: int = 60) -> list[dict]:
    """The best matching passages from the files this user has switched on."""
    sync()
    words = [w for w in dict.fromkeys(re.findall(r"\w{2,}", question[:4000].lower())) if w not in STOP][:24]
    if not words:
        return []
    match = " OR ".join(f'"{w}"' for w in words)
    # A file's name counts too: "what does the marketing book say" should reach Marketing.epub
    with get_conn() as c:
        rows = c.execute(
            "SELECT f.id, f.name, f.created_at, col.name AS collection_name, b.body, b.part, i.parts "
            "FROM brain_index b JOIN library_files f ON f.id=b.file_id "
            "JOIN brain_indexed i ON i.file_id=f.id "
            "LEFT JOIN library_collections col ON col.id=f.collection_id AND col.user_id=f.user_id "
            "WHERE brain_index MATCH ? AND f.user_id=? AND f.knowledge_enabled=1 "
            "AND (f.collection_id IS NULL OR col.knowledge_enabled=1) "
            "ORDER BY bm25(brain_index) LIMIT ?", (match, user_id, limit)).fetchall()
    out = []
    for r in rows:
        name = f"{r['collection_name']} / {r['name']}" if r["collection_name"] else r["name"]
        title = name if r["parts"] == 1 else f"{name} · section {r['part']}/{r['parts']}"
        out.append({"id": r["id"], "name": name, "title": title, "content": r["body"], "created_at": r["created_at"]})
    return out


def safe_sync() -> None:
    try:
        sync()
    except sqlite3.Error:
        import logging
        logging.exception("Brain indexing failed")
