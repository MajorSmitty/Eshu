"""Settings → Local Models."""
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import catalog
from app.auth import require_admin, require_user
from app.config import OLLAMA_BASE_URL
from app.db import get_conn
from app.hardware import limits

router = APIRouter(prefix="/api/models", tags=["models"])


def selected(uid: int, models: list[dict]) -> str:
    """The model this person picked, or "" for Auto if they didn't or it is gone."""
    with get_conn() as c:
        row = c.execute("SELECT name FROM user_model WHERE user_id=?", (uid,)).fetchone()
    return row[0] if row and any(m["name"] == row[0] and m["chat"] for m in models) else ""


class Choice(BaseModel):
    name: str = ""


class Job(BaseModel):
    job: str
    name: str = ""


@router.get("/overview")
def overview(uid: int = Depends(require_user)):
    try:
        models, running = catalog.installed(), True
    except (httpx.HTTPError, ValueError):
        models, running = [], False
    fixed, budget = catalog.choices(), limits()["model_budget_gb"]
    have = {m["name"].removesuffix(":latest") for m in models}
    return {
        "running": running, "ollama_installed": running or catalog.ollama_installed(), "models": models,
        "selected": selected(uid, models), "hardware": limits(), "jobs": fixed,
        "auto": {job: catalog.pick(job, models) for job in catalog.PREFERRED},
        "recommended": [{"name": n, "gb": gb, "about": about, "fits": gb <= budget * 0.92, "installed": n in have}
                        for n, gb, about in catalog.RECOMMENDED],
    }


@router.get("/picker")
def picker(uid: int = Depends(require_user)):
    """What the sidebar picker shows about each model."""
    try:
        models = [m for m in catalog.installed() if m["chat"]]
    except (httpx.HTTPError, ValueError):
        return {"models": []}
    try:
        with httpx.Client(timeout=3) as client:
            loaded = {m.get("name") for m in client.get(f"{OLLAMA_BASE_URL}/api/ps").json().get("models", [])}
    except (httpx.HTTPError, ValueError, AttributeError):
        loaded = set()
    fixed = catalog.choices()
    auto = {job: catalog.pick(job, models, fixed) for job in catalog.PREFERRED}
    about = {name: text for name, _, text in catalog.RECOMMENDED}
    return {"models": [{"name": m["name"], "gb": m["gb"], "vision": m["vision"], "tools": m["tools"], "fits": m["fits"],
                        "about": about.get(m["name"], ""), "loaded": m["name"] in loaded,
                        "auto_for": [job for job, name in auto.items() if name == m["name"]]} for m in models]}


@router.post("/choice")
def choose(body: Choice, uid: int = Depends(require_user)):
    with get_conn() as c:
        if body.name:
            c.execute("INSERT OR REPLACE INTO user_model VALUES (?,?)", (uid, body.name[:200]))
        else:
            c.execute("DELETE FROM user_model WHERE user_id=?", (uid,))
    return {"ok": True}


@router.post("/jobs")
def set_job(body: Job, admin: int = Depends(require_admin)):
    if body.job not in catalog.PREFERRED:
        raise HTTPException(400, "Unknown job")
    with get_conn() as c:
        if body.name:
            c.execute("INSERT OR REPLACE INTO model_choices VALUES (?,?)", (body.job, body.name[:200]))
        else:
            c.execute("DELETE FROM model_choices WHERE job=?", (body.job,))
    return {"ok": True}
