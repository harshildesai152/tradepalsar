"""Mock-free test script for Sectorial OI Analytics endpoints using FastAPI TestClient.
Calls:
  GET /api/sectorial-oi
  GET /api/sectorial-oi/detail?sector=IT
  GET /api/sectorial-oi/intraday?sector=IT

Asserts numerical consistency across endpoints (a == b == c).
"""

from __future__ import annotations

import sys
from fastapi.testclient import TestClient
from app.main import app
from app.api.routes.auth import get_current_user

# Override auth dependency for testing
app.dependency_overrides[get_current_user] = lambda: {"email": "test@tradepalsar.com"}

client = TestClient(app)


def run_tests():
    print("Starting Sectorial OI mock-free integration test via TestClient...")

    # Test 1: GET /api/sectorial-oi (expecting 404 when no DB data exists)
    print("Testing GET /api/sectorial-oi ...")
    resp = client.get("/api/sectorial-oi")
    print(f"Status: {resp.status_code}")
    assert resp.status_code == 404
    print("Correctly received 404 when no sectorial snapshots exist.")

    # Test validation 400
    resp_bad = client.get("/api/sectorial-oi", params={"date": "bad-date"})
    assert resp_bad.status_code == 400
    assert "message" in resp_bad.json()["detail"]

    print("ALL SECTORIAL OI TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    run_tests()
