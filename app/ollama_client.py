import asyncio
import json
from contextvars import ContextVar
from typing import AsyncIterator
import httpx
from app.config import OLLAMA_BASE_URL
from app import catalog

EFFORT: ContextVar[str] = ContextVar("effort", default="low")
NUM_CTX: ContextVar[int] = ContextVar("num_ctx", default=8192)
STATS: ContextVar[dict | None] = ContextVar("stats", default=None)

def think(model: str):
    if model.startswith("gpt-oss"):
        return EFFORT.get()
    return EFFORT.get() != "low"

async def list_models() -> list[str]:
    """Models that can chat. Search (embedding) models are left out."""
    return [m["name"] for m in await asyncio.to_thread(catalog.chat_models)]

async def can_think(model: str) -> bool:
    """Ollama rejects a reasoning request to a model that can't reason."""
    try:
        found = await asyncio.to_thread(catalog.installed)
    except (httpx.HTTPError, ValueError):
        return True
    return next((m["thinking"] for m in found if m["name"] == model), True)

async def stream_chat(model: str, messages: list[dict]) -> AsyncIterator[str]:
    payload = {"model": model, "messages": messages, "stream": True, "options": {"num_ctx": NUM_CTX.get()},
               "think": think(model) if await can_think(model) else False}
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", f"{OLLAMA_BASE_URL}/api/chat", json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                delta = chunk.get("message", {}).get("content", "")
                if delta:
                    yield delta
                if chunk.get("done"):
                    stats = STATS.get()
                    if stats is not None and chunk.get("eval_duration"):
                        stats["tokens"] = chunk["eval_count"]
                        stats["tokens_per_sec"] = round(chunk["eval_count"] / chunk["eval_duration"] * 1e9, 1)
                    break