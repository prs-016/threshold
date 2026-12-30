"""Shared field types for response models."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Optional

from pydantic import BeforeValidator


def _to_str(value: Any) -> Any:
    """Snowflake returns DATE/TIMESTAMP columns as date/datetime objects; SQLite returns str."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


DateStr = Annotated[str, BeforeValidator(_to_str)]
OptionalDateStr = Annotated[Optional[str], BeforeValidator(_to_str)]
