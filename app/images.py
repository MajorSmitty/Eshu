import asyncio, re
from urllib.parse import quote, urljoin, urlparse
import httpx
from ddgs import DDGS
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from app.auth import require_user

router = APIRouter(prefix="/api")
TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")

@router.get("/image")
async def image(url: str, uid: int = Depends(require_user)):
    from app.research import public
    try:
        async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "Mozilla/5.0 Eshu"}) as client:
            for _ in range(4):
                if not await asyncio.to_thread(public, url):
                    break
                async with client.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers["location"])
                        continue
                    kind = r.headers.get("content-type", "").split(";")[0]
                    if not r.is_success or kind not in TYPES:
                        break
                    body = b""
                    async for chunk in r.aiter_bytes():
                        body += chunk
                        if len(body) > 5_000_000:
                            raise HTTPException(413, "Image too large")
                return Response(body, media_type=kind, headers={
                    "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})
    except (httpx.HTTPError, KeyError):
        pass
    raise HTTPException(404, "Image unavailable")

async def find_images(query: str) -> list[dict]:
    try:
        return await asyncio.to_thread(lambda: list(DDGS().images(query, max_results=6, safesearch="on")))
    except Exception:
        return []

def embed(text: str, images: list[dict], used: set[int]) -> str:
    """Turn the model's [imgN] markers into proxied images with a source link."""
    def swap(match):
        n = int(match[1])
        if not 0 < n <= len(images) or n in used:
            return ""
        used.add(n)
        hit = images[n - 1]
        title = re.sub(r"[\[\]\n*]", " ", hit.get("title", "Image"))
        page = quote(hit.get("url", ""), safe=":/?&=%#")
        return (f"\n\n![{title}](/api/image?url={quote(hit['image'], safe='')})\n\n"
                f"*Image: [{urlparse(page).hostname or 'source'}]({page})*\n\n")
    return re.sub(r"\[img(\d+)\]", swap, text)
