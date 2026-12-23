"""Stands in front of every request: size limits, forged requests, headers, one log line."""

import json
import logging
import secrets
import sys
import time
from datetime import UTC, datetime

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..config import Settings
from ..say import Say, told
from .deps import SAFE, is_https
from .metrics import Metrics

log = logging.getLogger("milao.web")
MAX_BODY = 64_000

_POLICY = {
    "default-src": "'self'",
    "script-src": "'self'",
    "style-src": "'self'",
    "img-src": "'self' data:",
    "connect-src": "'self'",
    "object-src": "'none'",
    "base-uri": "'none'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
}
# The API reference page comes from FastAPI, which loads its viewer from a CDN.
_DOCS = _POLICY | {
    "script-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "style-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "img-src": "'self' data: https://fastapi.tiangolo.com",
}


def _policy(parts: dict[str, str]) -> str:
    return "; ".join(f"{name} {value}" for name, value in parts.items())


HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": _policy(_POLICY),
}


class TooLarge(Exception):
    pass


class Guard:
    def __init__(self, app, settings: Settings, metrics: Metrics):
        self.app, self.settings, self.metrics = app, settings, metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        began = time.perf_counter()
        request = Request(scope)
        path, method = scope["path"], scope["method"]
        request_id = secrets.token_hex(8)
        status = 500
        started = False

        async def send_with_headers(message):
            nonlocal status, started
            if message["type"] == "http.response.start":
                status, started = message["status"], True
                self._add_headers(MutableHeaders(scope=message), request, request_id)
            await send(message)

        limit = MAX_BODY
        if path.startswith("/api/import/"):
            limit += self.settings.max_upload_bytes
        read = 0

        async def receive_within_limit():
            nonlocal read
            message = await receive()
            read += len(message.get("body", b""))
            if read > limit:
                raise TooLarge
            return message

        try:
            if refusal := self._refuse(request, limit):
                return await refusal(scope, receive, send_with_headers)
            await self.app(scope, receive_within_limit, send_with_headers)
        except TooLarge:
            if not started:
                await _too_large(request)(scope, receive, send_with_headers)
        except Exception:
            log.exception("unhandled error", extra={"fields": {"request": request_id}})
            if not started:
                text = Say(
                    "Something went wrong here. Try again.", "এখানে একটা সমস্যা হয়েছে। আবার চেষ্টা করুন।"
                )
                body = {"detail": told(text, _lang(request)), "request": request_id}
                await JSONResponse(body, 500)(scope, receive, send_with_headers)
        finally:
            # The route's pattern, never the address itself, so labels stay few and private.
            route = getattr(scope.get("route"), "path", "other")
            seconds = time.perf_counter() - began
            self.metrics.request(method, route, status, seconds)
            if path not in ("/api/health", "/api/ready"):
                # No query string: people search for order numbers and TrxIDs.
                fields = {"method": method, "path": path, "status": status}
                fields |= {"ms": round(seconds * 1000, 1), "request": request_id}
                log.info("request", extra={"fields": fields})

    def _refuse(self, request: Request, limit: int) -> JSONResponse | None:
        path = request.url.path
        if int(request.headers.get("content-length") or 0) > limit:
            return _too_large(request)
        if (
            request.method not in SAFE
            and path.startswith("/api/")
            and not path.startswith("/api/webhooks/")
            and "x-milao" not in request.headers
        ):
            # Browsers never let another site add this header, so its absence means the
            # request may have been planted there (CSRF). Webhooks are signed instead.
            text = Say("This request did not come from Milao.", "অনুরোধটি মিলাও থেকে আসেনি।")
            return JSONResponse({"detail": told(text, _lang(request))}, 403)
        return None

    def _add_headers(self, headers: MutableHeaders, request: Request, request_id: str) -> None:
        path = request.url.path
        for name, value in HEADERS.items():
            headers.setdefault(name, value)
        if path == "/api/docs":
            headers["Content-Security-Policy"] = _policy(_DOCS)
        headers["X-Request-Id"] = request_id
        if is_https(request, self.settings):
            headers["Strict-Transport-Security"] = "max-age=31536000"
        if path.startswith("/api/"):
            headers["Cache-Control"] = "no-store"
        elif path.startswith("/assets/"):
            headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            headers["Cache-Control"] = "no-cache"


def _lang(request: Request) -> str:
    return Headers(scope=request.scope).get("x-milao-lang", "en")


def _too_large(request: Request) -> JSONResponse:
    text = Say(
        "That is too large. Files can be up to 20 MB: split it and retry.",
        "এটি বেশি বড়। ফাইল সর্বোচ্চ ২০ MB হতে পারে: ভাগ করে আবার দিন।",
    )
    return JSONResponse({"detail": told(text, _lang(request))}, 413)


class JsonLines(logging.Formatter):
    """One JSON object per line, which every cloud's log search understands."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "message": record.getMessage(),
        } | getattr(record, "fields", {})
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False)


def set_up_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines())
    logger = logging.getLogger("milao")
    logger.handlers, logger.propagate = [handler], False
    logger.setLevel(logging.INFO)
