"""CORS for the public, read-only endpoints: GET /api/v1/regions/{id}/summary,
the status feeds (/api/v1/feeds/status.json|.rss) and the open-data exports
(/api/v1/export/regions/{id}.csv|.json|/meta.json, /api/v1/export/all.zip).

The embeddable widget, feed readers and any NGO or research page may read
these from any origin. Every other route keeps the configured CORS_ORIGINS allow-list, which
the regular CORSMiddleware enforces.

This ASGI middleware sits outside CORSMiddleware and only acts on those
paths:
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
# Open-data feeds and exports (routers/open_data.py): also public and read-only.
# Exact shapes only, so no other route under /feeds or /export is opened.
PUBLIC_OPEN_DATA_PATHS = (
    re.compile(r"^/api/v1/feeds/status\.(json|rss)$"),
    re.compile(r"^/api/v1/export/regions/[^/]+(\.csv|\.json|/meta\.json)$"),
    re.compile(r"^/api/v1/export/all\.zip$"),
    # Data fingerprints (routers/attestations.py): roots, runs and proofs. GET only.
    re.compile(r"^/api/v1/attestations(/runs(/[^/]+)?|/proof|/[^/]+(/rows)?)?$"),

    re.compile(r"^/api/v1/export/matching\.(csv|json)$"),
)
_EXPOSED_DOWNLOAD_HEADERS = "Content-Disposition, Link"
_ALLOWED_METHODS = ("GET", "HEAD")
_ALLOWED_HEADERS = ("accept", "accept-language", "content-language", "cache-control")


def is_public_summary_path(path: str) -> bool:
    return bool(PUBLIC_SUMMARY_PATH.match(path or ""))


def is_open_data_path(path: str) -> bool:
    return any(p.match(path or "") for p in PUBLIC_OPEN_DATA_PATHS)


def is_public_path(path: str) -> bool:
    """Every path this middleware opens to any origin (GET/HEAD only)."""
    return is_public_summary_path(path) or is_open_data_path(path)


class PublicSummaryCORSMiddleware:
    def __init__(self, app: ASGIApp, max_age: int = 600) -> None:
        self.app = app
        self.max_age = max_age

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_public_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        method = scope["method"]
        headers = Headers(scope=scope)
        has_origin = "origin" in headers
        expose = is_open_data_path(scope.get("path", ""))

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
                if expose:
                    out["Access-Control-Expose-Headers"] = _EXPOSED_DOWNLOAD_HEADERS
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
