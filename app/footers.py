"""Notes about a reply (skills, sources, quote checks) are kept beside it, not inside its text."""
import json
import re

PATTERNS = (
    ("context", re.compile(r"\n\n\*Context given to the model: [^\n]*\*$")),
    ("skills", re.compile(r"\n\n\*Skill used: ([a-z0-9, -]+)\*$")),
    ("none", re.compile(r"\n\n\*No quoted sources in this reply\.\*$")),
    ("quotes", re.compile(r"\n\n\*\*Quote check\*\*\n\n((?:- [^\n]*: (?:found in the material|NOT found, verify this)\n?)+)$")),
)


def split(content: str) -> tuple[str, dict]:
    """The reply itself, and what the lines at its end said about it."""
    info: dict = {}
    changed = True
    while changed:
        changed = False
        for kind, pattern in PATTERNS:
            found = pattern.search(content)
            if not found:
                continue
            content, changed = content[:found.start()], True
            if kind == "skills":
                info["skills"] = found.group(1).split(", ")
            elif kind == "quotes":
                info["quote_check"] = [
                    {"name": line[2:].rsplit(": ", 1)[0], "found": line.endswith("found in the material") and "NOT" not in line.rsplit(": ", 1)[1]}
                    for line in found.group(1).strip().split("\n")]
    return content, info


def clean_message(row) -> dict:
    """A stored message with any old-style footer moved into its details."""
    item = dict(row)
    if item.get("role") == "assistant":
        item["content"], info = split(item["content"])
        if info:
            try:
                meta = json.loads(item.get("meta_json") or "{}")
            except ValueError:
                meta = {}
            item["meta_json"] = json.dumps({**info, **meta}, ensure_ascii=False)
    return item
