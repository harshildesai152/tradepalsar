"""TEMPORARY, log only (29 Dec 2026): which SENSEX contracts get a wrong OI, and whose OI it is.

Changes nothing: it watches the feed's BSE option packets, and once the chain is live it logs the
contracts whose OI cannot be right, next to the broker's REST answer and the NSE contract that has
the same token number. Removed again with the fix.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from app.core.timeframes import IST

logger = logging.getLogger(__name__)
INDEX = "SENSEX"


def start_audit(app) -> None:
    src = app.state.data_source
    if not hasattr(src, "_on_tick") or not hasattr(src, "_opt_token_map"):
        return
    seen: dict[str, dict] = {}
    inner = src._on_tick

    def note(t):
        oi = t["open_interest"]
        e = seen.setdefault(str(t.get("token")), {"n": 0, "first": oi, "oi": oi, "changes": 0})
        e["changes"] += oi != e["oi"]
        e["n"] += 1
        e.update(oi=oi, vol=t.get("volume_trade_for_the_day"), ltp=t.get("last_traded_price"),
                 ltt=t.get("last_traded_timestamp"), close=t.get("closed_price"))

    def spy(ticks):
        try:
            for t in ticks:
                if t.get("exchange_type") == 4 and "open_interest" in t:
                    note(t)
        except Exception:  # a log must never cost a tick
            pass
        inner(ticks)

    src._on_tick = spy
    app.state.tasks.append(asyncio.create_task(_run(app, src, seen)))


async def _stored_close(expiry: str) -> dict:
    from sqlalchemy import func, select

    from app.db import models
    from app.db.session import get_sessionmaker

    K = models.IndexOIStrike5m
    today = datetime.now(IST).date()
    async with get_sessionmaker()() as s:
        last = (await s.execute(select(func.max(K.bucket)).where(
            K.index_name == INDEX, K.expiry == expiry, K.trade_date < today,
            K.trade_date >= today - timedelta(days=6)))).scalar_one_or_none()
        if last is None:
            return {}
        rows = (await s.execute(select(K.strike, K.call_oi, K.put_oi, K.call_volume, K.put_volume).where(
            K.index_name == INDEX, K.expiry == expiry, K.bucket == last))).all()
    logger.info("OI audit: stored close %s, %d strikes", last.astimezone(IST), len(rows))
    return {float(k): {"CE": (c, cv), "PE": (p, pv)} for k, c, p, cv, pv in rows}


def _scan(master, tokens: set[str]) -> tuple[dict[str, list], dict[str, list[int]]]:
    """Other contracts with one of `tokens`, and the [first, last, count] token numbers of each F&O list."""
    twins: dict[str, list] = {}
    span: dict[str, list[int]] = {}
    for s in master:
        tok = str(s.token)
        if s.exch_seg in ("NFO", "BFO") and tok.isdigit():
            r = span.setdefault(s.exch_seg, [int(tok), int(tok), 0])
            r[0], r[1], r[2] = min(r[0], int(tok)), max(r[1], int(tok)), r[2] + 1
        if tok in tokens and s.exch_seg != "BFO":
            twins.setdefault(tok, []).append((s.exch_seg, s.symbol))
    return twins, span


async def _rest(src, exch: str, tokens: list[str]) -> dict:
    out = {}
    for i in range(0, len(tokens), 50):
        md = await src._market_data(mode="FULL", exchange_tokens={exch: tokens[i:i + 50]})
        for d in ((md.get("data") or {}).get("fetched") or []):
            out[str(d.get("symbolToken"))] = d
    return out


def _show(d: dict | None) -> str:
    if not d:
        return "-"
    return f"oi={d.get('opnInterest')} vol={d.get('tradeVolume')} ltp={d.get('ltp')} traded={d.get('exchTradeTime')}"


async def _run(app, src, seen) -> None:
    try:
        for _ in range(90):
            await asyncio.sleep(10)
            if src.get_live_option_chain(INDEX) is not None:
                break
        else:
            logger.warning("OI audit: no live %s chain, skipped", INDEX)
            return
        await asyncio.sleep(45)
        chain = src._opt_chains[INDEX]
        expiry, rows = chain["expiry"], chain["rows"]
        base = app.state.orchestrator.prev_close_oi.get(f"{INDEX}:{expiry}") or {}
        stored = await _stored_close(expiry)
        tokens = {r["token"] for r in rows}
        twins, span = await asyncio.to_thread(_scan, await src._get_scrip_master(), tokens)
        shared = [m for (ex, t), m in src._opt_token_map.items() if ex == "NFO" and ("BFO", t) in src._opt_token_map]
        logger.info(
            "OI audit %s:%s: %d contracts, %d quoted; token ranges [first, last, count] %s; %d %s tokens also exist "
            "elsewhere, %d of them on NFO; NSE index options that shared a token with a BSE option: %s",
            INDEX, expiry, len(rows), sum(t in seen for t in tokens), span, len(twins), INDEX,
            sum(any(e == "NFO" for e, _ in v) for v in twins.values()),
            [(m["index"], m["strike"], m["type"]) for m in shared])

        found, quiet, wrong_quiet = [], 0, 0
        for r in rows:
            tok, k, side = r["token"], r["strike"], r["type"]
            ws = seen.get(tok) or {}
            oi, vol = float(ws.get("oi") or 0), float(ws.get("vol") or 0)
            b = (base.get(k) or {}).get("call_oi" if side == "CE" else "put_oi")
            st = (stored.get(k) or {}).get(side)
            gap_live = abs(oi - b) - vol if b is not None else 0
            gap_close = abs(b - st[0]) if b is not None and st else 0
            quiet += vol == 0
            wrong_quiet += vol == 0 and gap_live > 0
            if gap_live > 20 or gap_close > max(2000, 0.5 * max(b or 0, (st or (0,))[0])):
                found.append((max(gap_live, gap_close), r, ws, b, st))
        found.sort(key=lambda f: -f[0])
        logger.info("OI audit: %d contracts without a trade today, %d of those with an OI other than the previous "
                    "close; %d contracts to look at, %d of them share a token", quiet, wrong_quiet, len(found),
                    sum(f[1]["token"] in twins for f in found))
        top = found[:45]
        busy = sorted(rows, key=lambda r: -float((seen.get(r["token"]) or {}).get("vol") or 0))[:3]
        top += [(0, r, seen.get(r["token"]) or {}, None, None) for r in busy]
        bfo = await _rest(src, "BFO", [f[1]["token"] for f in top])
        nfo = await _rest(src, "NFO", [f[1]["token"] for f in top
                                       if any(e == "NFO" for e, _ in twins.get(f[1]["token"], []))])
        for _gap, r, ws, b, st in top:
            tok = r["token"]
            logger.info("OI audit %s %.0f %s tok=%s | feed %s | rest %s | prev official=%s stored=%s | twin %s %s",
                        INDEX, r["strike"], r["type"], tok, ws, _show(bfo.get(tok)), b, st,
                        twins.get(tok), _show(nfo.get(tok)))
        now = datetime.now(IST)
        span_ = {"interval": "ONE_DAY", "fromdate": (now - timedelta(days=10)).strftime("%Y-%m-%d 09:15"),
                 "todate": now.strftime("%Y-%m-%d 15:30")}
        by_close = sorted(found, key=lambda f: -abs((f[3] or 0) - (f[4] or (0,))[0]))[:6]
        for _gap, r, _ws, _b, _st in by_close:
            tok = r["token"]
            for ex in ["BFO"] + (["NFO"] if any(e == "NFO" for e, _ in twins.get(tok, [])) else []):
                resp = await src._general_pool.execute(
                    "getOIData", lambda c, ex=ex, tok=tok: c.getOIData({"exchange": ex, "symboltoken": tok, **span_}))
                data = (resp.get("data") or []) if isinstance(resp, dict) else []
                logger.info("OI audit history %.0f %s %s:%s %s", r["strike"], r["type"], ex, tok,
                            [(d["time"][:10], d["oi"]) for d in data])
        logger.info("OI audit: done")
    except Exception:
        logger.exception("OI audit failed (nothing was changed)")
