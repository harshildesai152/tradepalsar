"""Pytest suite for Sectorial OI Analytics endpoints and consistency checks."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.api.routes.auth import get_current_user
from app.services.sectorial_oi_service import enabled_sectors

# Override auth dependency for tests
app.dependency_overrides[get_current_user] = lambda: {"email": "test@tradepalsar.com"}

client = TestClient(app)


def test_sectorial_oi_overview():
    response = client.get("/api/sectorial-oi")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == len(enabled_sectors())  # only STOCK_OI_SECTORS are collected
    for item in data:
        assert "sector" in item
        assert "putPrev" in item
        assert "putCur" in item
        assert "callPrev" in item
        assert "callCur" in item


def test_sectorial_oi_detail_and_consistency():
    sector = "IT"
    # 1. Overview
    resp_a = client.get("/api/sectorial-oi")
    assert resp_a.status_code == 200
    it_sum = next(s for s in resp_a.json() if s["sector"] == sector)
    put_prev_a = it_sum["putPrev"]
    call_prev_a = it_sum["callPrev"]

    # 2. Detail
    resp_b = client.get("/api/sectorial-oi/detail", params={"sector": sector})
    assert resp_b.status_code == 200
    detail = resp_b.json()
    assert detail["sector"] == sector

    put_prev_b = detail["putPrev"]
    put_buildup = detail["putBuildup"]
    put_unwinding = detail["putUnwinding"]
    calc_put_cur = put_prev_b + put_buildup + put_unwinding

    call_prev_b = detail["callPrev"]
    call_buildup = detail["callBuildup"]
    call_unwinding = detail["callUnwinding"]
    calc_call_cur = call_prev_b + call_buildup + call_unwinding

    assert abs(put_prev_b - put_prev_a) < 1e-2
    assert abs(call_prev_b - call_prev_a) < 1e-2

    # 3. Intraday
    resp_c = client.get("/api/sectorial-oi/intraday", params={"sector": sector})
    assert resp_c.status_code == 200
    intra = resp_c.json()
    assert intra["sector"] == sector
    points = intra["points"]
    assert len(points) > 0

    last_pt = points[-1]
    expected_net_put = put_buildup + put_unwinding
    expected_net_call = call_buildup + call_unwinding

    assert abs(last_pt["put"] - expected_net_put) < 1e-2
    assert abs(last_pt["call"] - expected_net_call) < 1e-2


def test_parameter_validation_errors():
    # Bad date format -> 400
    resp = client.get("/api/sectorial-oi", params={"date": "invalid-date"})
    assert resp.status_code == 400
    assert "message" in resp.json()["detail"]

    # Bad sector -> 400
    resp2 = client.get("/api/sectorial-oi/detail", params={"sector": "INVALIDSECTOR"})
    assert resp2.status_code == 400
    assert "message" in resp2.json()["detail"]

    # Bad time range (from >= to) -> 400
    resp3 = client.get("/api/sectorial-oi", params={"from": "15:00", "to": "09:15"})
    assert resp3.status_code == 400
    assert "message" in resp3.json()["detail"]
