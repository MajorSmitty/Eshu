"""Auto: works out what kind of request this is and picks an installed model for it."""
import asyncio
import re

from app import catalog

# Any one of these means code.
CODE = re.compile(
    r"```|\bTraceback\b|\bstack ?trace\b|\b(python|javascript|typescript|sql|html|css|node\.?js|docker(file)?|regex|npm|powershell|json|yaml|golang)\b"
    r"|\bc(\+\+|#)|\b(debug(ging)?|refactor|segfault|div)\b|\b(my|the|this|your) code\b|=>|</[a-z]\w*>|\bdef \w+\("
    r"|\b\w+\.(py|js|ts|tsx|jsx|css|html|java|cs|cpp|go|rs|sql|ps1|sh)\b"
    r"|\b(write|make|create|need)\b.{0,30}\b(function|script)\b (to|that|which)\b", re.I)
# These are written in a particular case, so the case matters.
CODE_CASED = re.compile(r"\b\w+(Error|Exception)\b|\bSELECT\b[\s\S]+\bFROM\b|\bReact\b.{0,40}\b(component|hook|state|app)\b")
# Everyday words too, so it takes two different ones.
MAYBE_CODE = re.compile(
    r"\b(code|function|loop|array|variable|class|api|script|bug|error|exception|query|database|endpoint|server|"
    r"print(s|ed|ing)?|import|string|syntax|library|compil\w+|react|git|pip|rust|java|bash)\b", re.I)
WRITING = re.compile(
    r"\b(write|rewrite|draft|edit|proofread|summari[sz]e|essay|story|letter|poem|analy[sz]e|compare|explain|outline|brainstorm)\b"
    r"|\bplan (a|an|my|our|out)\b", re.I)
FOLLOW_UP = re.compile(
    r"^\W*(and|also|now|but|so|ok|okay|yes|no|thanks|thank you|why|what about|how about|instead|again|then|continue|go on|make|try|same|shorter|longer)\b"
    r"|\b(it|that|them|those)\b|\bthis (one|code|error|part|function|version)\b", re.I)

LABELS = {"quick": "everyday chat", "writing": "writing", "code": "code"}


def signal(text: str) -> str | None:
    """What a message clearly asks for, or None."""
    if CODE.search(text) or CODE_CASED.search(text):
        return "code"
    if len({m.group(0).lower() for m in MAYBE_CODE.finditer(text)}) >= 2:
        return "code"
    return "writing" if len(text) > 600 or WRITING.search(text) else None


def is_follow_up(text: str) -> bool:
    return len(text) < 200 and bool(FOLLOW_UP.search(text.strip()))


def job_for(mode: str, asked: list[str], effort: str = "low") -> tuple[str, str]:
    """asked holds the person's own messages, newest last. Returns the job and why."""
    if mode == "debug":
        job, why = "code", "code"
    elif mode in ("humanize", "journal", "research"):
        job, why = "writing", "writing"
    else:
        last = asked[-1] if asked else ""
        job = signal(last)
        why = LABELS.get(job or "", "")
        if not job and is_follow_up(last):
            # Stay with the earlier task, so Ollama doesn't swap models for "and why is that?"
            for earlier in reversed(asked[:-1][-6:]):
                job = signal(earlier)
                if job:
                    why = "follow-up"
                    break
                if not is_follow_up(earlier):
                    break
        if not job:
            job, why = "quick", LABELS["quick"]
    # "Think hard" asks for the strongest model, which is the one chosen for code and reasoning.
    if effort == "high" and mode != "journal":
        job, why = "code", "think hard"
    return job, why


async def route(mode: str, asked: list[str], effort: str = "low", tools: bool = False) -> tuple[str, str]:
    """The model to use and a few words saying why."""
    models = await asyncio.to_thread(catalog.installed)
    job, why = job_for(mode, asked, effort)
    return catalog.pick(job, models, catalog.choices(), tools) or catalog.PREFERRED["quick"][0], why


async def pick_model(mode: str, asked: list[str]) -> str:
    return (await route(mode, asked))[0]
