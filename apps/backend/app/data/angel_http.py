"""Angel's REST calls over connections that stay open.

The SmartApi library opens a new connection for every call: 3.5 KB sent and a TLS handshake
on 0.1 CPU, where the request itself is half of that. The stock-OI sweep alone makes a call
or more a second, and Render's free plan counts every byte sent (5 GB a month).

Only the connections are shared. Each call still has a `Session` of its own, as in
`requests.request`, so nothing passes from one Angel account to another.
"""
from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import ProtocolError

_adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16)  # its pools are thread-safe


def request(method: str, url: str, **kwargs) -> requests.Response:
    """`requests.request`, on a connection an earlier call left open when there is one."""
    session = requests.Session()
    session.mount("https://", _adapter)
    try:
        return session.request(method, url, **kwargs)
    except requests.exceptions.ConnectionError as e:
        # Angel closed the idle connection just as it was used: the call was never answered.
        # The same on a new connection means real trouble, and then this second try raises.
        if not (e.args and isinstance(e.args[0], ProtocolError)):
            raise
        return session.request(method, url, **kwargs)


class _Requests:
    """The `requests` module as the library sees it."""

    request = staticmethod(request)

    def __getattr__(self, name: str):
        return getattr(requests, name)


def install() -> None:
    """Idempotent; call it before a SmartConnect is used."""
    import SmartApi.smartConnect as sc  # type: ignore

    if not isinstance(sc.requests, _Requests):
        sc.requests = _Requests()
