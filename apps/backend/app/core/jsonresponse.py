"""IST-normalising JSON response for FastAPI.

The engine mixes IST-aware datetimes with some that end up UTC (e.g. values
round-tripped through the DB). Rather than fix every field, this response class
converts EVERY datetime in EVERY response to Indian Standard Time (+05:30) at
serialisation time -- so the client always sees IST, consistently.

Naive datetimes are assumed to already be IST wall-clock (the engine's
convention) and are simply stamped with the IST tzinfo.
"""
from __future__ import annotations

import re
from datetime import datetime

from fastapi.responses import JSONResponse

from app.core.timeframes import IST

# Matches ISO-8601 datetime strings (with an offset or Z) that pydantic's
# model_dump() may have already produced before this serializer runs.
_ISO_DT = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:?\d{2}|Z)$"
)


def _stamp_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        # Naive = already IST wall-clock. localize() (NOT replace) applies the
        # correct +05:30, not pytz's historical LMT (+05:53).
        return IST.localize(dt)
    return dt.astimezone(IST)


def _to_ist(obj):
    """Recursively convert datetimes (objects OR ISO strings) to IST."""
    if isinstance(obj, datetime):
        return _stamp_ist(obj)
    if isinstance(obj, str) and _ISO_DT.match(obj):
        try:
            return _stamp_ist(datetime.fromisoformat(obj.replace("Z", "+00:00")))
        except ValueError:
            return obj
    if isinstance(obj, dict):
        return {k: _to_ist(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_ist(v) for v in obj]
    return obj


def to_ist_jsonable(obj):
    """The exact JSON-safe form ISTJSONResponse sends (datetimes -> IST ISO
    strings). For payloads sent outside an HTTP response, e.g. a WebSocket
    frame that must match the REST body byte-for-byte in shape."""
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(_to_ist(obj))


class ISTJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        # jsonable_encoder turns datetimes (incl. our IST-stamped ones) into ISO
        # strings that json.dumps can handle.
        from fastapi.encoders import jsonable_encoder
        return super().render(jsonable_encoder(_to_ist(content)))
