"""Matching by meaning (local embeddings), with shared words as the fallback."""
import hashlib, json, math, re
import httpx
from app.config import OLLAMA_BASE_URL
from app.db import get_conn

MODEL = "nomic-embed-text"


def words(text: str) -> set[str]:
    return set(re.findall(r"\w{4,}", text.lower()))


def bm25(question: str, texts: list[str]) -> list[float]:
    """Keyword scores, scaled so the best text is 1."""
    docs = [re.findall(r"\w{3,}", t.lower()) for t in texts]
    average = sum(map(len, docs)) / (len(docs) or 1) or 1
    scores = [0.0] * len(docs)
    for term in set(re.findall(r"\w{3,}", question.lower())):
        counts = [d.count(term) for d in docs]
        found = sum(1 for n in counts if n)
        weight = math.log(1 + (len(docs) - found + 0.5) / (found + 0.5))
        for i, n in enumerate(counts):
            if n:
                scores[i] += weight * n * 2.2 / (n + 1.2 * (0.25 + 0.75 * len(docs[i]) / average))
    top = max(scores, default=0) or 1
    return [s / top for s in scores]


def embed(texts: list[str]) -> list[list[float]]:
    r = httpx.post(f"{OLLAMA_BASE_URL}/api/embed", json={"model": MODEL, "input": texts}, timeout=120)
    r.raise_for_status()
    return r.json()["embeddings"]


def cosine(a, b) -> float:
    size = (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
    return sum(x * y for x, y in zip(a, b)) / size if size else 0.0


def similarity(question: str, texts: list[str]) -> list[float] | None:
    """How close each text is in meaning, or None without the local embedding model."""
    try:
        keys = [hashlib.sha1((MODEL + t).encode()).hexdigest() for t in texts]
        with get_conn() as c:
            found = [c.execute("SELECT vector FROM embeddings WHERE key=?", (k,)).fetchone() for k in keys]
        vectors = [json.loads(row[0]) if row else None for row in found]
        missing = [i for i, v in enumerate(vectors) if v is None]
        if missing:
            for i, vector in zip(missing, embed(["search_document: " + texts[i] for i in missing])):
                vectors[i] = vector
                with get_conn() as c:
                    c.execute("INSERT OR IGNORE INTO embeddings VALUES (?,?)", (keys[i], json.dumps(vector)))
        asked = embed(["search_query: " + question])[0]
    except (httpx.HTTPError, KeyError):
        return None
    return [cosine(asked, v) for v in vectors]


def rank(question: str, texts: list[str], most_new: int = 200) -> list[tuple[float, bool]]:
    """(score, relevant) for each text. Vectors are cached, at most most_new are made per call."""
    asked = words(question)
    shared = [len(asked & words(t)) / (len(asked) or 1) for t in texts]
    try:
        keys = [hashlib.sha1((MODEL + t).encode()).hexdigest() for t in texts]
        with get_conn() as c:
            have = {}
            for k in set(keys):
                row = c.execute("SELECT vector FROM embeddings WHERE key=?", (k,)).fetchone()
                if row:
                    have[k] = json.loads(row[0])
        new = list({k: t for k, t in zip(keys, texts) if k not in have}.items())[:most_new]
        for i in range(0, len(new), 32):
            batch = new[i:i + 32]
            vectors = embed(["search_document: " + t for _, t in batch])
            with get_conn() as c:
                for (k, _), v in zip(batch, vectors):
                    have[k] = v
                    c.execute("INSERT OR IGNORE INTO embeddings VALUES (?,?)", (k, json.dumps(v)))
        q = embed(["search_query: " + question])[0]
    except (httpx.HTTPError, KeyError):
        # Keep retrieval useful when Ollama or the embedding model is unavailable.
        # BM25 handles exact phrases and common short terms better than set overlap alone.
        lexical = bm25(question, texts)
        fallback = [max(s, 0.7 * b) for s, b in zip(shared, lexical)]
        return [(score, score > 0) for score in fallback]
    out = []
    for k, s, key_score in zip(keys, shared, bm25(question, texts)):
        meaning = cosine(q, have[k]) if k in have else 0.0
        out.append((meaning + 0.3 * key_score, meaning > 0.55 or s >= 0.3))
    return out
