"""Incognito chat: nothing about it is written to the database or the logs.

The browser holds the conversation and sends all of it each time. Saved memory,
notes, calendar, other chats and tools (which can queue things to save) stay out.
"""
import asyncio
import json
from contextlib import aclosing
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from app.attachments import Attachment, build_messages, check, has_zip, vision_model
from app.auth import require_user
from app.ollama_client import EFFORT, stream_chat
from app.prompts import build_system_prompt
from app.research import research, guidance
from app import footers
from app.router import route
from app.skills import relevant_skill_blocks_for_user, used_footer
from app.turns import in_turn

router = APIRouter(prefix="/api")


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    attachments: list[Attachment] = []


class IncognitoPayload(BaseModel):
    messages: list[Turn]
    model: str | None = None
    mode: str = "general"
    effort: str = "low"


@router.post("/incognito/stream")
async def incognito_stream(payload: IncognitoPayload, user_id: int = Depends(require_user)):
    if not payload.messages or payload.messages[-1].role != "user":
        raise HTTPException(400, "Write a message first")
    rows = [{"role": t.role, "content": t.content, "attachments": check(t.attachments)} for t in payload.messages]
    EFFORT.set(payload.effort if payload.effort in ("low", "medium", "high") else "low")
    skill_blocks = [] if payload.mode == "journal" else await asyncio.to_thread(
        relevant_skill_blocks_for_user, user_id, rows[-1]["content"], surface="incognito")

    model, why = payload.model, ""
    if not model:
        model, why = await route("debug" if has_zip(rows) else payload.mode,
                                 [r["content"] for r in rows if r["role"] == "user"], EFFORT.get())
    if any(r["attachments"] and '"kind": "image"' in r["attachments"] for r in rows):
        seeing = await vision_model(model)
        if seeing != model:
            model, why = seeing, "reads images"
    system = build_system_prompt("", payload.mode, skill_blocks)
    messages, trimmed = build_messages(system, rows)

    async def events():
        try:
            yield f"data: {json.dumps({'model': model, 'why': why, 'trimmed': trimmed})}\n\n"
            stream = research(model, messages, guidance=guidance("", skill_blocks)) if payload.mode == "research" else stream_chat(model, messages)
            async with aclosing(in_turn(user_id, model, stream)) as replies:
                async for delta in replies:
                    item = delta if isinstance(delta, dict) else {"delta": delta}
                    yield f"data: {json.dumps(item)}\n\n"
            if skill_blocks:
                yield f"data: {json.dumps({'meta': footers.split(used_footer(skill_blocks))[1]})}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': f'Model request failed: {exc}'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
