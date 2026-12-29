"""Parsers for portable AI conversation exports.

The parser reads source files as data only. Archive members are size-bounded,
path-checked, and never executed. Binary assets are represented as visible
placeholders unless a provider's export contains safe plain-text content.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import tarfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

MAX_ARCHIVE_MEMBERS = 50_000
MAX_ARCHIVE_UNPACKED_BYTES = 1024 * 1024 * 1024
MAX_ARCHIVE_MEMBER_BYTES = 500 * 1024 * 1024
MAX_JSON_BYTES = 500 * 1024 * 1024
MAX_IMPORT_CHATS = 50_000


def stamp(value) -> str | None:
    """Normalize timestamps to the database's UTC-naive ISO representation."""
    try:
        if isinstance(value, (int, float)):
            d = datetime.fromtimestamp(value, timezone.utc)
        elif isinstance(value, str) and value[:4].isdigit():
            d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        elif isinstance(value, str):
            found = re.match(r"(\w{3})\w* (\d+), (\d{4}), ([\d:]+)\s*([AP]M)", " ".join(value.split()))
            if not found:
                return None
            d = datetime.strptime(" ".join(found.groups()), "%b %d %Y %I:%M:%S %p")
        else:
            return None
        if d.tzinfo:
            d = d.astimezone(timezone.utc)
        return d.strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, AttributeError, OverflowError, OSError):
        return None


def plain(markup: str) -> str:
    markup = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d|tr|pre|section)>", "\n", markup)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", markup))).strip()


def _attachment_name(value: dict, fallback: str = "Imported attachment") -> str:
    for key in ("file_name", "filename", "name", "title"):
        item = value.get(key)
        if isinstance(item, str) and item.strip():
            return Path(item.replace("\\", "/")).name[:180]
    return fallback


def _attachment_placeholder(name: str) -> dict:
    safe_name = Path(name.replace("\\", "/")).name[:180] or "Imported attachment"
    return {"name": safe_name, "kind": "text",
            "data": "Attachment reference preserved from the source export. Original binary content was not embedded during conversation import."}


def _normalize_message(role: str, content: str, when=None, attachments=None) -> dict | None:
    role = "user" if role in ("user", "human") else "assistant" if role in ("assistant", "ai", "model") else ""
    content = (content or "").strip()
    if not role or (not content and not attachments):
        return None
    return {"role": role, "content": content, "at": stamp(when),
            "attachments": [_attachment_placeholder(str(a)) for a in (attachments or [])]}


def chat(ident, title, messages):
    messages = [m for m in messages if m]
    if not messages:
        return None
    first_at = next((m.get("at") for m in messages if m.get("at")), None)
    external = str(ident or hashlib.sha1(f"{title}|{first_at}|{messages[0]['content'][:300]}".encode()).hexdigest())
    return {"external_id": external[:180], "title": (str(title or "Imported chat").strip() or "Imported chat")[:180],
            "at": first_at, "messages": messages}


def chatgpt(data):
    items = data.get("conversations", []) if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = list(items.values())
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return
    for conv in items:
        if not isinstance(conv, dict):
            continue
        mapping, node, seen, out = conv.get("mapping") or {}, conv.get("current_node"), set(), []
        if not isinstance(mapping, dict):
            continue
        while node in mapping and node not in seen:
            seen.add(node)
            msg = (mapping[node] or {}).get("message") or {}
            role = ((msg.get("author") or {}).get("role"))
            content = msg.get("content") or {}
            parts = content.get("parts") or [] if isinstance(content, dict) else []
            text_parts, attachments = [], []
            for part in parts:
                if isinstance(part, str):
                    text_parts.append(part)
                elif isinstance(part, dict):
                    if isinstance(part.get("text"), str):
                        text_parts.append(part["text"])
                    elif any(k in part for k in ("asset_pointer", "file_id", "image_url", "audio", "video", "filename", "name")):
                        attachments.append(_attachment_name(part))
            metadata = msg.get("metadata") or {}
            if not isinstance(metadata, dict):
                metadata = {}
            for item in metadata.get("attachments") or []:
                if isinstance(item, dict):
                    attachments.append(_attachment_name(item))
            normalized = _normalize_message(role, "\n".join(text_parts), msg.get("create_time") or conv.get("create_time"), attachments)
            if normalized:
                out.append(normalized)
            node = (mapping[node] or {}).get("parent")
        result = chat(conv.get("id") or conv.get("conversation_id"), conv.get("title"), out[::-1])
        if result:
            yield result


def claude(data):
    items = data.get("conversations", []) if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = list(items.values())
    if not isinstance(items, list):
        return
    for conv in items:
        if not isinstance(conv, dict):
            continue
        out = []
        for message in conv.get("chat_messages") or conv.get("messages") or []:
            if not isinstance(message, dict):
                continue
            content = message.get("text")
            attachments = []
            if not content:
                blocks = message.get("content") or []
                if isinstance(blocks, str):
                    content = blocks
                else:
                    texts = []
                    for block in blocks:
                        if not isinstance(block, dict):
                            continue
                        if block.get("type") == "text":
                            texts.append(str(block.get("text", "")))
                        elif block.get("type") in ("image", "document", "file", "tool_result"):
                            attachments.append(_attachment_name(block))
                    content = "\n".join(texts)
            author = message.get("author") if isinstance(message.get("author"), dict) else {}
            sender = message.get("sender") or message.get("role") or author.get("role")
            normalized = _normalize_message(sender, str(content or ""), message.get("created_at") or message.get("timestamp") or conv.get("created_at"), attachments)
            if normalized:
                out.append(normalized)
        result = chat(conv.get("uuid") or conv.get("id"), conv.get("name") or conv.get("title"), out)
        if result:
            yield result


def generic_json(data):
    """Import common role/content arrays used by smaller AI tools and gateways."""
    items = data.get("conversations", data.get("chats", [])) if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return
    for conv in items:
        if not isinstance(conv, dict):
            continue
        messages = conv.get("messages") or conv.get("chat_messages") or []
        out = []
        for m in messages:
            if not isinstance(m, dict):
                continue
            content = m.get("content") or m.get("text") or m.get("message") or ""
            if isinstance(content, list):
                content = "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
            normalized = _normalize_message(m.get("role") or m.get("sender") or "", str(content),
                                            m.get("created_at") or m.get("timestamp") or m.get("time"))
            if normalized:
                out.append(normalized)
        result = chat(conv.get("id") or conv.get("uuid"), conv.get("title") or conv.get("name"), out)
        if result:
            yield result


def activity(prompt: str, reply: str, when):
    prompt = re.sub(r"^Prompted\s+", "", prompt.strip())
    at = stamp(when)
    out = [_normalize_message("user", prompt, at)]
    if reply:
        out.append(_normalize_message("assistant", reply, at))
    ident = "gemini-" + hashlib.sha1(f"{when}{prompt}".encode()).hexdigest()
    return chat(ident, prompt[:80], out)


def gemini_json(data):
    items = data.get("activity", data.get("items", [])) if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", ""))
        if title.startswith("Prompted"):
            reply = "\n\n".join(plain(h.get("html", "")) for h in item.get("safeHtmlItem") or [] if isinstance(h, dict))
            result = activity(title, reply, item.get("time") or item.get("date"))
            if result:
                yield result
        elif item.get("prompt"):
            result = activity(str(item.get("prompt")), str(item.get("response") or item.get("reply") or ""), item.get("time") or item.get("created_at"))
            if result:
                yield result


def eshu_backup(chats_data, messages_data):
    """Import conversation history from an Eshu personal export ZIP.

    This imports chats and messages only. Full Eshu backup restoration remains
    available through Settings → Backup/Restore and is not mixed into AI imports.
    """
    chats = chats_data.get("chats", []) if isinstance(chats_data, dict) else chats_data
    messages = messages_data.get("messages", []) if isinstance(messages_data, dict) else messages_data
    if not isinstance(chats, list) or not isinstance(messages, list):
        return
    by_chat: dict[str, list[dict]] = {}
    for item in messages:
        if isinstance(item, dict) and item.get("chat_id") is not None:
            by_chat.setdefault(str(item["chat_id"]), []).append(item)
    for source_chat in chats:
        if not isinstance(source_chat, dict):
            continue
        out = []
        for message in by_chat.get(str(source_chat.get("id")), []):
            attachments = []
            raw_attachments = message.get("attachments")
            if isinstance(raw_attachments, str):
                try:
                    raw_attachments = json.loads(raw_attachments)
                except (ValueError, TypeError):
                    raw_attachments = []
            if isinstance(raw_attachments, list):
                attachments = [_attachment_name(a) if isinstance(a, dict) else str(a) for a in raw_attachments[:20]]
            normalized = _normalize_message(message.get("role", ""), str(message.get("content") or ""),
                                            message.get("created_at") or source_chat.get("created_at"), attachments)
            if normalized:
                out.append(normalized)
        external = source_chat.get("external_id") or f"eshu-{source_chat.get('id')}"
        result = chat(external, source_chat.get("title") or "Imported Eshu chat", out)
        if result:
            yield result


def generic_json_lines(path: Path):
    """Read newline-delimited generic conversation exports one record at a time."""
    with path.open("r", encoding="utf-8-sig", errors="replace") as src:
        for line in src:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            for result in generic_json([item]):
                yield result


def gemini_html(text: str):
    # Current Takeout HTML exports use outer-cell/content-cell blocks. Keep the
    # parser tolerant of whitespace and nested markup variants from Takeout.
    for cell in re.split(r'class="outer-cell', text)[1:]:
        body = re.search(r'class="content-cell[^\"]*body-1\"[^>]*>(.*?)</div>\s*<div class="content-cell', cell, re.S)
        if not body:
            continue
        pieces = re.split(r"<br\s*/?>", body[1])
        for i, piece in enumerate(pieces):
            first = plain(pieces[0])
            when = plain(piece)
            if first.startswith("Prompted") and stamp(when):
                result = activity(plain("\n".join(pieces[:i])), plain("<br>".join(pieces[i + 1:])), when)
                if result:
                    yield result
                break


def _safe_member_name(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/"))
    return bool(name) and not path.is_absolute() and ".." not in path.parts and not re.match(r"^[A-Za-z]:", name)


def safe_extract_zip(zip_path: Path, dest_dir: Path, kinds: tuple) -> list[Path]:
    """Extract only whitelisted conversation files with bounded expansion."""
    root = dest_dir.resolve()
    extracted: list[Path] = []
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_MEMBERS:
            raise ValueError("Export contains too many archive entries")
        total = sum(max(0, item.file_size) for item in infos if not item.is_dir())
        if total > MAX_ARCHIVE_UNPACKED_BYTES:
            raise ValueError("Export is too large after extraction")
        candidates = [item for item in infos if not item.is_dir() and PurePosixPath(item.filename).suffix.lower() in kinds]
        if len(candidates) > 500:
            # Prefer known conversation files; avoid scanning unrelated exports.
            preferred = [item for item in candidates if "conversation" in PurePosixPath(item.filename).name.lower() or "myactivity" in PurePosixPath(item.filename).name.lower() or PurePosixPath(item.filename).name.lower() in {"chats.json", "messages.json"}]
            candidates = preferred or candidates[:500]
        for item in candidates:
            if not _safe_member_name(item.filename):
                continue
            if item.file_size > MAX_JSON_BYTES:
                raise ValueError("An export data file is too large to parse")
            if item.flag_bits & 0x1:
                raise ValueError("Password-protected export archives are not supported")
            # Ignore pathological compression ratios; ordinary JSON exports are far below this.
            if item.file_size > 10 * 1024 * 1024 and item.compress_size and item.file_size / item.compress_size > 2000:
                raise ValueError("Export contains a highly compressed archive entry")
            target = (dest_dir / item.filename).resolve()
            if not target.is_relative_to(root):
                raise ValueError("Unsafe archive path")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(item) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            extracted.append(target)
    return extracted


def safe_extract_tar(tar_path: Path, dest_dir: Path, kinds: tuple) -> list[Path]:
    root = dest_dir.resolve()
    extracted: list[Path] = []
    with tarfile.open(tar_path, "r:*") as archive:
        members = archive.getmembers()
        if len(members) > MAX_ARCHIVE_MEMBERS:
            raise ValueError("Export contains too many archive entries")
        total = sum(max(0, m.size) for m in members if m.isfile())
        if total > MAX_ARCHIVE_UNPACKED_BYTES:
            raise ValueError("Export is too large after extraction")
        candidates = [m for m in members if m.isfile() and PurePosixPath(m.name).suffix.lower() in kinds]
        if len(candidates) > 500:
            preferred = [m for m in candidates if "conversation" in PurePosixPath(m.name).name.lower() or "myactivity" in PurePosixPath(m.name).name.lower() or PurePosixPath(m.name).name.lower() in {"chats.json", "messages.json"}]
            candidates = preferred or candidates[:500]
        for item in candidates:
            if not _safe_member_name(item.name) or item.size > MAX_JSON_BYTES:
                continue
            target = (dest_dir / item.name).resolve()
            if not target.is_relative_to(root):
                raise ValueError("Unsafe archive path")
            target.parent.mkdir(parents=True, exist_ok=True)
            src = archive.extractfile(item)
            if src is None:
                continue
            with src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            extracted.append(target)
    return extracted


def detect_provider(upload_path: Path) -> str | None:
    """Guess which service made an export from its file names and the start of its data."""
    name = upload_path.name.lower()
    if name.endswith((".tgz", ".tar.gz", ".gz", ".html")):
        return "gemini"  # Google Takeout
    if name.endswith(".jsonl"):
        return "generic"

    def from_head(head: bytes) -> str | None:
        if b'"mapping"' in head:
            return "chatgpt"
        if b'"chat_messages"' in head:
            return "claude"
        if b'"Prompted' in head:
            return "gemini"
        return "generic" if b'"messages"' in head else None

    if not name.endswith(".zip"):
        with open(upload_path, "rb") as handle:
            return from_head(handle.read(1 << 20))
    try:
        with zipfile.ZipFile(upload_path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir() and not i.flag_bits & 0x1]
            names = [PurePosixPath(i.filename).name.lower() for i in infos]
            if "chats.json" in names and "messages.json" in names:
                return "eshu"
            if any("myactivity" in n for n in names):
                return "gemini"
            data = [i for i in infos if i.filename.lower().endswith((".json", ".jsonl"))]
            data.sort(key=lambda i: "conversation" not in PurePosixPath(i.filename).name.lower())
            for info in data[:20]:
                with zf.open(info) as src:
                    found = from_head(src.read(1 << 20))
                if found:
                    return found
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ValueError("That ZIP file is damaged or can't be opened") from exc
    return None


def parse_export(provider: str, upload_path: Path, job_id: str) -> tuple[list[dict], list[str]]:
    """Return normalized conversations plus actionable notes for the preview."""
    provider = provider.lower()
    if provider not in {"chatgpt", "claude", "gemini", "generic", "eshu"}:
        raise ValueError("Unsupported AI provider")
    kinds = (".json", ".html") if provider == "gemini" else (".json", ".jsonl") if provider == "generic" else (".json",)
    temp = upload_path.parent / f"parsed-{job_id}"
    temp.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    try:
        name = upload_path.name.lower()
        if name.endswith((".zip",)):
            files = safe_extract_zip(upload_path, temp, kinds)
        elif name.endswith((".tgz", ".tar.gz", ".gz")):
            files = safe_extract_tar(upload_path, temp, kinds)
        else:
            files = [upload_path]
        preferred = []
        for f in files:
            lower = f.name.lower()
            if provider == "chatgpt" and (lower == "conversations.json" or re.match(r"conversations[-_]?\d+\.json$", lower)):
                preferred.append(f)
            elif provider == "claude" and ("conversation" in lower or lower.endswith(".json")):
                preferred.append(f)
            elif provider == "gemini" and ("myactivity" in lower or lower.endswith(".html") or lower.endswith(".json")):
                preferred.append(f)
            elif provider == "generic":
                preferred.append(f)
            elif provider == "eshu" and lower in {"chats.json", "messages.json"}:
                preferred.append(f)
        if preferred:
            files = preferred
        conversations: list[dict] = []
        notes: list[str] = []
        seen: set[str] = set()
        if provider == "eshu":
            named_files = {f.name.lower(): f for f in files}
            chats_file, messages_file = named_files.get("chats.json"), named_files.get("messages.json")
            if not chats_file or not messages_file:
                notes.append("This does not look like an Eshu personal export: chats.json and messages.json are required")
            else:
                try:
                    chats_data = json.loads(chats_file.read_text(encoding="utf-8-sig", errors="replace"))
                    messages_data = json.loads(messages_file.read_text(encoding="utf-8-sig", errors="replace"))
                    conversations = list(eshu_backup(chats_data, messages_data))[:MAX_IMPORT_CHATS]
                    notes.append("Imported conversation history only. Use Eshu Settings → Backup/Restore for a full Eshu account restore. Original binary attachments are represented as references.")
                except (ValueError, TypeError, OSError) as exc:
                    notes.append(f"Eshu export could not be reconstructed ({type(exc).__name__})")
        for file_path in ([] if provider == "eshu" else files):
            if file_path.stat().st_size > MAX_JSON_BYTES:
                notes.append(f"{file_path.name}: file exceeds the parser limit")
                continue
            try:
                if file_path.suffix.lower() == ".jsonl" and provider == "generic":
                    parsed = list(generic_json_lines(file_path))
                elif file_path.suffix.lower() in (".html", ".htm"):
                    parsed = list(gemini_html(file_path.read_text(encoding="utf-8", errors="replace"))) if provider == "gemini" else []
                else:
                    data = json.loads(file_path.read_text(encoding="utf-8-sig", errors="replace"))
                    first = data[0] if isinstance(data, list) and data else data
                    if provider == "chatgpt" and isinstance(first, dict) and "mapping" in first:
                        parsed = list(chatgpt(data))
                    elif provider == "claude" and isinstance(first, dict) and ("chat_messages" in first or "messages" in first):
                        parsed = list(claude(data))
                    elif provider == "gemini":
                        parsed = list(gemini_json(data))
                    elif provider == "generic":
                        if isinstance(first, dict) and "mapping" in first:
                            parsed = list(chatgpt(data))
                        elif isinstance(first, dict) and "chat_messages" in first:
                            parsed = list(claude(data))
                        elif isinstance(first, dict) and ("messages" in first or "chat_messages" in first):
                            parsed = list(generic_json(data))
                        elif isinstance(first, dict) and ("activity" in first or "items" in first):
                            parsed = list(gemini_json(data))
                        else:
                            parsed = []
                    else:
                        parsed = []
                for conversation in parsed:
                    if conversation and conversation["external_id"] not in seen:
                        seen.add(conversation["external_id"])
                        conversations.append(conversation)
                    if len(conversations) >= MAX_IMPORT_CHATS:
                        notes.append(f"Import preview capped at {MAX_IMPORT_CHATS:,} conversations")
                        break
            except (ValueError, AttributeError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
                notes.append(f"{file_path.name}: couldn't parse this file ({type(exc).__name__})")
            if len(conversations) >= MAX_IMPORT_CHATS:
                break
        if not files:
            notes.append("No supported conversation JSON/HTML files were found in this archive")
        if not conversations and not notes:
            notes.append(f"No {provider} conversations were recognized. Check the provider and export type.")
        return conversations, notes[:12]
    finally:
        shutil.rmtree(temp, ignore_errors=True)
