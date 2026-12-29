"""What models Ollama has, what each can do, and which one to use for a job."""
import shutil
import os

import httpx

from app.config import OLLAMA_BASE_URL
from app.db import get_conn
from app.hardware import limits

# Preference order per job when nothing was chosen; only models that fit this computer count.
PREFERRED = {
    "quick": ["qwen3.5:4b", "qwen3.5:9b", "qwen3.5:2b", "gemma4:12b", "gpt-oss:20b"],
    "writing": ["gemma4:12b", "gpt-oss:20b", "qwen3.5:9b", "qwen3.5:4b"],
    "code": ["gpt-oss:20b", "gemma4:12b", "qwen3.5:9b", "qwen3.5:4b"],
}
# Offered as one-click downloads. Sizes are approximate, in GB.
RECOMMENDED = [
    ("qwen3.5:2b", 2.7, "Light chat for older computers"),
    ("qwen3.5:4b", 3.4, "Fast everyday chat, reads images, uses tools"),
    ("qwen3.5:9b", 6.6, "Better answers, still quick on a mid-range card"),
    ("gemma4:12b", 8.0, "Strong at writing and at reading images"),
    ("gpt-oss:20b", 14.0, "Strongest for code and reasoning"),
    ("nomic-embed-text", 0.3, "Helps Eshu find memories and documents by meaning"),
]
_shown: dict[str, list[str]] = {}  # capabilities by model digest; asking Ollama is slow


def init_models() -> None:
    with get_conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS model_choices (job TEXT PRIMARY KEY, name TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS user_model (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL)")


def installed() -> list[dict]:
    """Every installed model. Raises httpx.HTTPError if Ollama can't be reached."""
    with httpx.Client(timeout=15) as client:
        reply = client.get(f"{OLLAMA_BASE_URL}/api/tags")
        reply.raise_for_status()
        found = []
        for tag in reply.json().get("models", []):
            name = tag.get("name", "")
            if not name:
                continue
            key = tag.get("digest") or name
            if key not in _shown:
                try:
                    shown = client.post(f"{OLLAMA_BASE_URL}/api/show", json={"model": name})
                    if shown.is_success and "capabilities" in shown.json():
                        _shown[key] = shown.json()["capabilities"]
                except (httpx.HTTPError, ValueError):
                    pass
            can = _shown.get(key)
            search = "embed" in name if can is None else "completion" not in can
            gb = round(tag.get("size", 0) / 1024 ** 3, 1)
            found.append({"name": name, "gb": gb, "chat": not search, "search": search,
                          "vision": "vision" in (can or []), "tools": "tools" in (can or []),
                          "thinking": can is None or "thinking" in can,
                          "fits": gb <= limits()["model_budget_gb"] * 0.92})
    return found


def chat_models() -> list[dict]:
    return [m for m in installed() if m["chat"]]


def choices() -> dict[str, str]:
    """Models the admin fixed for a job."""
    try:
        with get_conn() as c:
            return dict(c.execute("SELECT job, name FROM model_choices").fetchall())
    except Exception:  # table not created yet
        return {}


def pick(job: str, models: list[dict], fixed: dict[str, str] | None = None, tools: bool = False) -> str | None:
    """The fixed choice, else a preferred model that fits, else whatever suits this computer."""
    usable = [m for m in models if m["chat"]]
    if tools:  # only models that can use tools, unless there are none
        usable = [m for m in usable if m.get("tools")] or usable
    wanted = (fixed or {}).get(job)
    if wanted and any(m["name"] == wanted for m in usable):
        return wanted
    local = [m for m in usable if "cloud" not in m["name"]] or usable
    fitting = {m["name"]: m for m in local if m["fits"]}
    for name in PREFERRED[job]:
        if name in fitting:
            return name
    if fitting:
        by_size = sorted(fitting.values(), key=lambda m: m["gb"])
        if job == "quick":  # smallest that is still capable
            return next((m["name"] for m in by_size if m["gb"] >= 2), by_size[-1]["name"])
        return by_size[-1]["name"]
    return min(local, key=lambda m: m["gb"])["name"] if local else None


def small_model() -> str:
    """For short background jobs such as reading a calendar request."""
    try:
        return pick("quick", installed(), choices()) or PREFERRED["quick"][0]
    except (httpx.HTTPError, ValueError):
        return PREFERRED["quick"][0]


def ollama_installed() -> bool:
    default = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    return bool(shutil.which("ollama")) or os.path.exists(default)
