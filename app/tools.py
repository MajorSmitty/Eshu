"""Tools the model may call: calculator, document search and sandboxed Python."""
import ast, asyncio, operator
import httpx
from app import sandbox
from app.agent import propose
from app.config import OLLAMA_BASE_URL
from app.context import rank
from app.db import get_conn
from app.ollama_client import NUM_CTX, stream_chat

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.USub: operator.neg}


def calculate(expression: str) -> str:
    def walk(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.UnaryOp):
            return OPS[type(n.op)](walk(n.operand))
        if isinstance(n, ast.BinOp):
            a, b = walk(n.left), walk(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6):
                raise ValueError("power too large")
            return OPS[type(n.op)](a, b)
        raise ValueError("only arithmetic is allowed")
    return str(walk(ast.parse(expression, mode="eval").body))


def search_files(uid: int, query: str) -> str:
    with get_conn() as c:
        rows = c.execute("SELECT name, content FROM documents WHERE user_id=?", (uid,)).fetchall()
    parts = [f"[{n}]\n{t[i:i + 1500]}" for n, t in rows for i in range(0, len(t), 1500)]
    best = sorted(zip(rank(query, parts), parts), reverse=True)[:4]
    return "\n\n".join(p for (_, ok), p in best if ok) or "Nothing found."


def run_python(code: str) -> str:
    return sandbox.run(code)


def spec(name: str, about: str, arg: str) -> dict:
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {
        "type": "object", "properties": {arg: {"type": "string"}}, "required": [arg]}}}


TOOLS = [spec("calculate", "Evaluate arithmetic", "expression"),
         spec("search_files", "Search the user's project documents", "query"),
         spec("run_python", "Run Python without network access and return what it prints", "code"),
         {"type": "function", "function": {"name": "add_event", "description": "Propose a calendar event (needs approval). when is YYYY-MM-DDTHH:MM. label is Work, Personal, Family, Health, Social or Travel",
          "parameters": {"type": "object", "properties": {"title": {"type": "string"}, "when": {"type": "string"}, "location": {"type": "string"}, "label": {"type": "string"}}, "required": ["title", "when"]}}},
         {"type": "function", "function": {"name": "save_note", "description": "Propose saving a note (needs approval)",
          "parameters": {"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}}, "required": ["title", "body"]}}}]


async def chat_with_tools(uid: int, model: str, messages: list[dict]):
    """Yields status dicts, then answer text."""
    messages = list(messages)
    run = {"calculate": calculate, "search_files": lambda query: search_files(uid, query), "run_python": run_python,
           "add_event": lambda title, when, location="", label="": propose(uid, "add_event",
               {"title": str(title), "when": str(when), "location": str(location), "label": str(label)}),
           "save_note": lambda title, body: propose(uid, "save_note", {"title": str(title), "body": str(body)})}
    async with httpx.AsyncClient(timeout=600) as client:
        for _ in range(5):
            r = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json={
                "model": model, "messages": messages, "tools": TOOLS, "stream": False,
                "options": {"num_ctx": NUM_CTX.get()}})
            if r.status_code == 400:
                yield {"status": "This model can't use tools, answering without them…"}
                async for delta in stream_chat(model, messages):
                    yield delta
                return
            r.raise_for_status()
            reply = r.json()["message"]
            calls = reply.get("tool_calls")
            if not calls:
                yield reply.get("content", "")
                return
            messages.append(reply)
            for call in calls:
                name, args = call["function"]["name"], call["function"].get("arguments", {})
                yield {"status": f"Using {name}…"}
                try:
                    result = await asyncio.to_thread(run[name], **args)
                except Exception as exc:
                    result = f"Tool failed: {exc}"
                messages.append({"role": "tool", "tool_name": name, "content": result[:4000]})
                if name == "run_python":
                    yield f"Ran this code:\n\n```python\n{args.get('code', '')}\n```\n\nOutput:\n\n```\n{result[:2000]}\n```\n\n"
    yield "I stopped after five rounds of tool use."
