"""Safe, relevance-ranked code ZIP reader for chat attachments.

The compressed archive is read directly from the UploadFile spool. Only text
source files are retained, and only the most relevant excerpts are sent to the
LLM on each turn; a large repository is never dumped wholesale into context.
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import PurePosixPath
from typing import BinaryIO

from fastapi import HTTPException
from app.context import bm25

SEP = "\x1e"
MAX_FILE = 2 * 1024 * 1024
MAX_STORED = 8_000_000
MAX_FILES = 3_000
MAX_ARCHIVE_ENTRIES = 50_000
MAX_ARCHIVE_UNCOMPRESSED = 1024 * 1024 * 1024
WINDOW = 36_000

SKIP_DIRS = {".git", "node_modules", "dist", "build", "venv", ".venv", "__pycache__", "__MACOSX", "target", ".next", ".turbo", "coverage", ".pytest_cache", ".mypy_cache"}
SKIP_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "credentials.json", "credentials.yml", "credentials.yaml", "secrets.json", "secrets.yml", "secrets.yaml", "config.local.json", "known_hosts", "id_rsa", "id_ed25519", ".ds_store"}
SKIP_TYPES = {".pem", ".key", ".pfx", ".p12", ".p8", ".keystore", ".svg", ".map", ".lock", ".pyc", ".bin", ".exe", ".dll", ".so"}
KINDS = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".md", ".txt", ".json", ".jsonl", ".yml", ".yaml", ".toml",
         ".ini", ".cfg", ".css", ".scss", ".html", ".xml", ".sql", ".go", ".rs", ".java", ".kt", ".c", ".cpp", ".h",
         ".hpp", ".cs", ".rb", ".php", ".swift", ".sh", ".ps1", ".bat", ".csv", ".vue", ".svelte", ".lua", ".r", ".env.example"}
NAMES = {"Dockerfile", "Makefile", "Procfile", ".gitignore", ".dockerignore", ".env.example", "Justfile"}


def wanted(path: PurePosixPath) -> bool:
    name = path.name
    if path.is_absolute() or ".." in path.parts or SKIP_DIRS & set(path.parts) or name in SKIP_NAMES or path.suffix.lower() in SKIP_TYPES:
        return False
    if name.startswith(".env") and name != ".env.example":
        return False
    return name in NAMES or path.suffix.lower() in KINDS


def read_zip(source: bytes | bytearray | BinaryIO) -> str:
    """Read relevant UTF-8 project files without extracting archive paths."""
    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    try:
        if hasattr(stream, "seek"):
            stream.seek(0)
        z = zipfile.ZipFile(stream)
    except (zipfile.BadZipFile, OSError, ValueError):
        raise HTTPException(400, "Not a valid ZIP archive")

    files: list[str] = []
    total_chars = 0
    skipped = 0
    try:
        infos = z.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise HTTPException(413, "That code archive contains too many files")
        expanded = sum(info.file_size for info in infos if not info.is_dir())
        if expanded > MAX_ARCHIVE_UNCOMPRESSED:
            raise HTTPException(413, "That code archive expands beyond the safe 1 GB limit")

        for member in infos:
            if member.is_dir():
                continue
            path = PurePosixPath(member.filename.replace("\\", "/"))
            if not wanted(path) or member.file_size > MAX_FILE or len(files) >= MAX_FILES:
                skipped += 1
                continue
            if member.flag_bits & 0x1:
                skipped += 1
                continue
            if member.file_size > 10 * 1024 * 1024 and member.compress_size and member.file_size / member.compress_size > 2000:
                skipped += 1
                continue
            try:
                with z.open(member) as src:
                    raw = src.read(MAX_FILE + 1)
                if len(raw) > MAX_FILE:
                    skipped += 1
                    continue
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                skipped += 1
                continue
            except (RuntimeError, NotImplementedError):
                skipped += 1
                continue
            except zipfile.BadZipFile:
                raise HTTPException(400, "That ZIP archive is damaged")
            if "\0" in text:
                skipped += 1
                continue
            remaining = MAX_STORED - total_chars
            if remaining <= 0:
                skipped += 1
                continue
            if len(text) > remaining:
                # Keep a partial final file only if it is still useful, and be explicit.
                if remaining < 1500:
                    skipped += 1
                    continue
                text = text[:remaining]
                skipped += 1
            total_chars += len(text)
            safe_name = member.filename.replace(SEP, "").replace("\n", " ").replace("\r", " ")[:500]
            files.append(f"{SEP}{safe_name}\n{text.replace(SEP, '').replace(chr(13) + chr(10), chr(10))}")
    finally:
        z.close()

    if not files:
        raise HTTPException(400, "No readable code or text files found in that ZIP")
    warning = (f"Indexed {len(files):,} source files. Skipped {skipped:,} dependencies, builds, secrets, binaries, oversized files or unsupported encodings. "
               f"Indexed text is capped at {MAX_STORED:,} characters; Eshu selects relevant files per question.")
    return warning + "".join(files)


def named(path: str, question: str) -> int:
    q = question.lower()
    p = PurePosixPath(path.lower())
    for text, score in ((str(p), 3), (p.name, 2), (p.stem, 1)):
        if len(text) > 2 and re.search(rf"(?<![\w-]){re.escape(text)}(?![\w-])", q):
            return score
    return 0


def render(data: str, latest: str, earlier: str, budget: int, whole: bool = False) -> str:
    note, *parts = data.split(SEP)
    files = [p.split("\n", 1) for p in parts if "\n" in p]
    tree = "\n".join(f"- {name} ({text.count(chr(10)) + 1} lines)" for name, text in files)
    if len(tree) > 5_000:
        tree = tree[:5_000] + "\n- (file list truncated)"
    words = bm25(f"{latest} {earlier}", [f"{name} {text[:30_000]}" for name, text in files])

    def rank(i: int):
        name, text = files[i]
        readme = PurePosixPath(name).name.lower().startswith("readme")
        config = PurePosixPath(name).name.lower() in {"dockerfile", "pyproject.toml", "package.json", "requirements.txt"}
        return (-named(name, latest), -named(name, earlier), -(words[i] + 0.35 * readme + 0.15 * config), len(text))

    left, shown = max(0, budget - len(tree) - len(note)), []
    for i in sorted(range(len(files)), key=rank):
        name, text = files[i]
        if len(text) <= left:
            shown.append(f"--- {name} ---\n{text}")
            left -= len(text)
        elif not whole and left > 2500 and (named(name, latest) or not shown):
            shown.append(f"--- {name} (excerpt; full file not in this context window) ---\n{text[:left]}")
            left = 0
    hidden = len(files) - len(shown)
    tail = (f"\n\n{hidden} of {len(files)} indexed files are not shown in this context. You have NOT read those files; do not guess their contents. "
            "Ask the user to name a file or ask a focused question so the relevant files can be selected.") if hidden else ""
    return f"{note}\n\nRepository file index:\n{tree}\n\n" + "\n\n".join(shown) + tail
