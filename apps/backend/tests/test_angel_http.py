"""Angel's REST calls keep their connection open (app/data/angel_http.py)."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from app.data import angel_http


@pytest.fixture()
def server(monkeypatch):
    """A plain HTTP server that counts connections; `drop` closes the next one without an answer."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        connections, calls, drop, cookies = 0, 0, 0, []

        def setup(self):
            super().setup()
            Handler.connections += 1

        def do_POST(self):
            Handler.calls += 1
            Handler.cookies.append(self.headers.get("Cookie"))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if Handler.drop:
                Handler.drop -= 1
                self.close_connection = True
                return
            self.send_response(200)
            self.send_header("Set-Cookie", "account=one")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    monkeypatch.setattr(requests.Session, "mount", lambda self, prefix, adapter, _m=requests.Session.mount:
                        _m(self, "http://" if prefix == "https://" and adapter is angel_http._adapter else prefix, adapter))
    monkeypatch.setenv("NO_PROXY", "*")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{srv.server_port}/"
    yield Handler
    srv.shutdown()
    angel_http._adapter.close()


def test_calls_share_a_connection_but_nothing_else(server):
    for _ in range(5):
        assert angel_http.request("POST", server.url, data="{}", timeout=5).text == "ok"
    assert (server.calls, server.connections) == (5, 1)
    assert set(server.cookies) == {None}                 # one account's cookie never reaches another


def test_a_connection_closed_by_angel_is_replaced(server):
    angel_http.request("POST", server.url, data="{}", timeout=5)
    server.drop = 1
    assert angel_http.request("POST", server.url, data="{}", timeout=5).text == "ok"
    assert server.connections == 2


def test_real_trouble_is_not_hidden(server):
    server.drop = 9
    with pytest.raises(requests.exceptions.ConnectionError):
        angel_http.request("POST", server.url, data="{}", timeout=5)
    assert server.calls == 2                             # one more try, not a storm


def test_the_library_uses_it():
    sc = pytest.importorskip("SmartApi.smartConnect")
    angel_http.install()
    angel_http.install()
    assert sc.requests.request is angel_http.request and sc.requests.Session is requests.Session
