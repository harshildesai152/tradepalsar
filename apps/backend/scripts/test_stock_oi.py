"""Test script for Stock OI Analytics endpoints (/api/expiries, /api/stock-oi, /api/stock-series)."""

from __future__ import annotations

import sys
from fastapi.testclient import TestClient
from app.main import app
from app.api.routes.auth import get_current_user

app.dependency_overrides[get_current_user] = lambda: {"email": "test@gmail.com"}

client = TestClient(app)


def run_tests():
    print("Testing Stock OI analytics endpoints...")

    # 1. /api/expiries
    resp1 = client.get("/api/expiries", params={"symbol": "RELIANCE"})
    print(f"GET /api/expiries status: {resp1.status_code}")
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert "expiries" in data1
    print(f"Expiries: {data1['expiries']}")

    # 2. /api/stock-oi (expecting 404 when no DB data exists)
    resp2 = client.get("/api/stock-oi", params={"symbol": "RELIANCE", "from": "09:15", "to": "15:40"})
    print(f"GET /api/stock-oi status: {resp2.status_code}")
    assert resp2.status_code == 404
    print("Correctly received 404 when no snapshots exist.")

    # 3. /api/stock-series (expecting 404 when no DB data exists)
    resp3 = client.get("/api/stock-series", params={"symbol": "RELIANCE", "since": "09:15"})
    print(f"GET /api/stock-series status: {resp3.status_code}")
    assert resp3.status_code == 404
    print("Correctly received 404 when no series data exists.")

    print("ALL STOCK OI ANALYTICS TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    run_tests()
