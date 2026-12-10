"""Keep Angel's SDK from writing credentials into the logs.

SmartApi's `smartConnect` logs every failed REST call through logzero with the
full request headers (`X-PrivateKey` = the API key, sometimes the
`Authorization: Bearer <jwt>`), so they ended up in the Render logs (Dec 10
2026). This filter, attached to the SDK's own logger, masks those values in
every record, and drops the "no rows" (AB1012) getOIData answers, which are
expected for option contracts that did not trade and are already handled by
the caller.
"""
from __future__ import annotations

import logging
import re

_MASK = "***"
_PATTERNS = [
    # 'X-PrivateKey': 'abc'  /  "X-PrivateKey": "abc"
    (re.compile(r"""(['"]X-PrivateKey['"]\s*:\s*['"])[^'"]*(['"])""", re.I), rf"\g<1>{_MASK}\g<2>"),
    (re.compile(r"""(['"]Authorization['"]\s*:\s*['"])[^'"]*(['"])""", re.I), rf"\g<1>{_MASK}\g<2>"),
    (re.compile(r"""(['"]X-MACAddress['"]\s*:\s*['"])[^'"]*(['"])""", re.I), rf"\g<1>{_MASK}\g<2>"),
    (re.compile(r"""(['"](?:password|totp|refreshToken|jwtToken|feedToken)['"]\s*:\s*['"])[^'"]*(['"])""", re.I),
     rf"\g<1>{_MASK}\g<2>"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]+"), f"Bearer {_MASK}"),
    (re.compile(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), _MASK),  # any JWT
]


def redact(text: str) -> str:
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


class AngelRedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        if "getOIData" in msg and "AB1012" in msg:
            return False  # "no OI rows" for an untraded contract: expected, handled
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


_FILTER = AngelRedactFilter()


def install() -> None:
    """Attach the filter to the SDK's loggers (idempotent, never raises)."""
    targets: list[logging.Logger] = []
    try:
        import SmartApi.smartConnect as sc  # type: ignore

        if isinstance(getattr(sc, "logger", None), logging.Logger):
            targets.append(sc.logger)
    except Exception:
        pass
    try:
        import logzero  # type: ignore

        if isinstance(getattr(logzero, "logger", None), logging.Logger):
            targets.append(logzero.logger)
    except Exception:
        pass
    for lg in targets:
        if _FILTER not in lg.filters:
            lg.addFilter(_FILTER)
        for h in lg.handlers:  # records reaching a handler directly are masked too
            if _FILTER not in h.filters:
                h.addFilter(_FILTER)
