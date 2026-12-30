"""Admin-token guard for write endpoints that change shared state."""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException, status

from config import settings


def require_admin(x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token")) -> None:
    """Allow the request only when X-Admin-Token matches the ADMIN_TOKEN env var.

    Closed by default: with ADMIN_TOKEN unset every guarded endpoint answers 403.
    """
    expected = settings.admin_token
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin endpoints are disabled. Set ADMIN_TOKEN on the server to enable them.",
        )
    if not x_admin_token or not hmac.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or missing X-Admin-Token header.")
