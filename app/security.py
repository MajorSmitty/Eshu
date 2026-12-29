"""Security headers, cross-site request blocking and login throttling."""
import time
from urllib.parse import urlparse
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; "
                               "style-src 'self' 'unsafe-inline'; media-src 'self' blob:; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


class Security:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        # A proxy such as Tailscale's secure address may pass the address the browser used separately.
        hosts = (headers.get("host"), headers.get("x-forwarded-host"))
        if scope["method"] not in ("GET", "HEAD", "OPTIONS") and origin and urlparse(origin).netloc not in hosts:
            return await JSONResponse({"detail": "Cross-site request blocked"}, 403)(scope, receive, send)

        async def add(message):
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    out[name] = value
                # Ask before reusing a saved page, or an update can leave the old screens showing.
                if out.get("content-type", "").startswith("text/html"):
                    out["Cache-Control"] = "no-cache"
            await send(message)

        await self.app(scope, receive, add)


class RequestBodyTooLarge(Exception):
    pass


class RequestBodyLimit:
    """Reject oversized requests before handlers parse multipart uploads.

    This is a streaming ASGI guard: it counts chunks and does not buffer the
    request body in memory. FastAPI/Starlette can continue spooling uploads.
    """
    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        declared = headers.get("content-length")
        if declared:
            try:
                if int(declared) > self.max_bytes:
                    return await JSONResponse({"detail": f"Request exceeds the {self.max_bytes // (1024 * 1024)} MB server request limit"}, status_code=413)(scope, receive, send)
            except ValueError:
                return await JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)(scope, receive, send)

        received = 0
        response_started = False

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestBodyTooLarge()
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except RequestBodyTooLarge:
            if not response_started:
                await JSONResponse({"detail": f"Request exceeds the {self.max_bytes // (1024 * 1024)} MB server request limit"}, status_code=413)(scope, receive, send)


WINDOW, TRIES = 300, 5
_failed: dict[tuple, list[float]] = {}


def throttled(key: tuple, tries: int = TRIES) -> bool:
    now = time.monotonic()
    recent = [t for t in _failed.get(key, []) if now - t < WINDOW]
    _failed[key] = recent
    return len(recent) >= tries


def failed(key: tuple) -> None:
    _failed.setdefault(key, []).append(time.monotonic())


def succeeded(key: tuple) -> None:
    _failed.pop(key, None)
