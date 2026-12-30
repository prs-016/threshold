"""CORS for the one public, read-only endpoint: GET /api/v1/regions/{id}/summary.

The embeddable widget (and any NGO page) may read a region's summary from any
origin. Every other route keeps the configured CORS_ORIGINS allow-list, which
the regular CORSMiddleware enforces.

This ASGI middleware sits outside CORSMiddleware and only acts on the summary
path:
- OPTIONS preflight: answered here (GET/HEAD only, no credentials).
- GET/HEAD: the Origin header is removed before the request reaches the
  allow-list middleware (so it adds nothing), and the response gets
  ``Access-Control-Allow-Origin: *``. No credentials header is ever sent, so
  browsers will not attach cookies to these cross-origin reads.
Any other method, or any other path, passes through untouched.
"""
from __future__ import annotations

import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PUBLIC_SUMMARY_PATH = re.compile(r"^/api/v1/regions/[^/]+/summary/?$")
_ALLOWED_METHODS = ("GET", "HEAD")
_ALLOWED_HEADERS = ("accept", "accept-language", "content-language", "cache-control")


def is_public_summary_path(path: str) -> bool:
    return bool(PUBLIC_SUMMARY_PATH.match(path or ""))


class PublicSummaryCORSMiddleware:
    def __init__(self, app: ASGIApp, max_age: int = 600) -> None:
        self.app = app
        self.max_age = max_age

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_public_summary_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        method = scope["method"]
        headers = Headers(scope=scope)
        has_origin = "origin" in headers

        if method == "OPTIONS" and has_origin and "access-control-request-method" in headers:
            await self._preflight(headers)(scope, receive, send)
            return

        if method not in _ALLOWED_METHODS:
            await self.app(scope, receive, send)
            return

        # Hide the Origin from the allow-list CORS middleware for this path only.
        inner_scope = dict(scope)
        inner_scope["headers"] = [(k, v) for k, v in scope["headers"] if k.lower() != b"origin"]

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start" and has_origin:
                out = MutableHeaders(scope=message)
                for name in ("access-control-allow-credentials", "access-control-allow-origin"):
                    if name in out:
                        del out[name]
                out["Access-Control-Allow-Origin"] = "*"
            await send(message)

        await self.app(inner_scope, receive, send_with_cors)

    def _preflight(self, headers: Headers) -> PlainTextResponse:
        requested_method = headers.get("access-control-request-method", "").upper()
        requested_headers = [
            h.strip().lower() for h in headers.get("access-control-request-headers", "").split(",") if h.strip()
        ]
        cors = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": ", ".join(_ALLOWED_METHODS),
            "Access-Control-Allow-Headers": ", ".join(_ALLOWED_HEADERS),
            "Access-Control-Max-Age": str(self.max_age),
        }
        if requested_method not in _ALLOWED_METHODS:
            return PlainTextResponse("Disallowed CORS method", status_code=400, headers=cors)
        if any(h not in _ALLOWED_HEADERS for h in requested_headers):
            return PlainTextResponse("Disallowed CORS headers", status_code=400, headers=cors)
        return PlainTextResponse("OK", status_code=200, headers=cors)
