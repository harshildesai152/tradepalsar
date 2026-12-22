"use client";

import React, { useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { cn } from "@/lib/utils";
import { API, Btn, Dialog, Notice, day, inputCls, inr } from "./shared";

const SOURCES = [
  ["manual", "New trade"],
  ["journal", "My journal"],
  ["signal", "Signals"],
];

function Segmented({ label, options, value, onChange }) {
  return (
    <div role="group" aria-label={label} className="flex gap-1 p-1 bg-secondary rounded-xl">
      {options.map(([id, text]) => (
        <button
          key={id}
          type="button"
          aria-pressed={value === id}
          onClick={() => onChange(id)}
          className={cn(
            "flex-1 rounded-lg px-2 py-1.5 text-xs font-bold cursor-pointer",
            value === id ? "bg-card text-foreground! shadow-sm" : "text-muted-foreground! hover:text-foreground!"
          )}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** Stock / index search against the platform's own tracked list. */
function SymbolField({ picked, onPick }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (picked || !q.trim()) return undefined;
    let live = true;
    const t = setTimeout(() => {
      apiGet(`${API}/symbols`, { params: { q: q.trim() } })
        .then((d) => {
          if (!live) return;
          setHits(d.symbols);
          setFailed(false);
        })
        .catch(() => live && setFailed(true));
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q, picked]);

  if (picked) {
    return (
      <div className="flex items-center justify-between gap-2 border border-border rounded-xl px-3.5 py-2">
        <span className="min-w-0">
          <span className="block text-xs font-extrabold truncate">{picked.symbol}</span>
          <span className="block text-[11px] text-muted-foreground font-semibold">
            {picked.cmp != null ? `Current price ${inr(picked.cmp)}` : "Current price not available"}
          </span>
        </span>
        <Btn kind="soft" className="px-2.5 py-1.5 text-[11px]" onClick={() => onPick(null)}>
          Change
        </Btn>
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <input className={inputCls} aria-label="Stock or index" placeholder="Search stock or index" autoComplete="off" value={q} onChange={(e) => setQ(e.target.value)} />
      {failed && <Notice>Could not search right now. Please try again.</Notice>}
      {q.trim() && hits.length > 0 && (
        <ul className="max-h-44 overflow-y-auto border border-border rounded-xl p-1">
          {hits.map((h) => (
            <li key={h.symbol}>
              <button type="button" onClick={() => onPick(h)} className="w-full flex justify-between gap-3 px-2.5 py-2 rounded-lg hover:bg-secondary text-left cursor-pointer">
                <span className="min-w-0">
                  <span className="block text-xs font-bold">{h.symbol}</span>
                  <span className="block text-[11px] text-muted-foreground truncate">{h.name}</span>
                </span>
                <span className="text-xs font-semibold tabular-nums shrink-0">{inr(h.cmp)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Pick one row from the user's journal or from the active signals. */
function SourceList({ source, picked, onPick }) {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    const load =
      source === "journal"
        ? apiGet("/api/journal/trades", { params: { limit: 50 } }).then((d) =>
            d.data.trades.map((t) => ({ id: String(t.id), side: t.direction === "LONG" ? "BUY" : "SELL", symbol: t.symbol, detail: `${t.status === "OPEN" ? "Open" : "Closed"} · ${day(t.createdAt)}` }))
          )
        : apiGet("/api/signals").then((d) =>
            d.signals.map((s) => ({ id: s.id, side: s.signal_type, symbol: s.symbol, detail: `Entry ${inr(s.entry)} · ${s.timeframe}` }))
          );
    load.then((r) => live && setRows(r)).catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [source]);

  if (failed) return <Notice>Could not load the list. Please try again.</Notice>;
  if (!rows) return <p className="text-xs text-muted-foreground font-semibold">Loading…</p>;
  if (!rows.length) {
    return (
      <p className="text-xs text-muted-foreground font-semibold">
        {source === "journal" ? "Your journal has no trades yet." : "There are no active signals right now."}
      </p>
    );
  }
  return (
    <ul className="max-h-56 overflow-y-auto space-y-1">
      {rows.map((r) => (
        <li key={r.id}>
          <button
            type="button"
            aria-pressed={picked === r.id}
            onClick={() => onPick(r.id)}
            className={cn(
              "w-full flex justify-between gap-3 px-3 py-2 rounded-xl border text-left cursor-pointer",
              picked === r.id ? "border-indigo-500 bg-indigo-500/10" : "border-border hover:bg-secondary"
            )}
          >
            <span className="text-xs font-bold">
              <span className={r.side === "BUY" ? "text-emerald-700 dark:text-emerald-400" : "text-rose-700 dark:text-rose-400"}>{r.side}</span> {r.symbol}
            </span>
            <span className="text-[11px] text-muted-foreground font-semibold">{r.detail}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

export function ShareTradeDialog({ room, onClose, onShared }) {
  const [source, setSource] = useState("manual");
  const [picked, setPicked] = useState(null); // journal / signal id
  const [symbol, setSymbol] = useState(null);
  const [instrument, setInstrument] = useState("EQUITY");
  const [side, setSide] = useState("BUY");
  const [f, setF] = useState({ entry: "", stop_loss: "", target: "", timeframe: "Intraday", contract: "" });
  const [note, setNote] = useState("");
  const [position, setPosition] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k) => (e) => setF((v) => ({ ...v, [k]: e.target.value }));
  const num = (v) => (v === "" ? null : Number(v));
  const ready = source === "manual" ? symbol && f.entry : picked;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body =
      source === "manual"
        ? {
            source, instrument, side, note, symbol: symbol.symbol, contract: f.contract || null, timeframe: f.timeframe,
            entry: num(f.entry), stop_loss: num(f.stop_loss), target: num(f.target),
          }
        : { source, source_id: picked, note, include_position: source === "journal" && position };
    try {
      onShared(await apiPost(`${API}/rooms/${room.id}/trades`, body));
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  const price = (key, label, required) => (
    <label className="block space-y-1.5 text-xs font-bold">
      <span>{label}</span>
      <input className={inputCls} type="number" inputMode="decimal" min="0" step="any" required={required} value={f[key]} onChange={set(key)} />
    </label>
  );

  return (
    <Dialog title="Share a trade" onClose={onClose}>
      <p className="text-xs text-muted-foreground font-medium">
        {room.kind === "group"
          ? `Everyone in ${room.name} (${room.member_count}) will see this.`
          : `Only you and ${room.name} will see this.`}
      </p>
      <Segmented
        label="Trade source"
        options={SOURCES}
        value={source}
        onChange={(v) => {
          setSource(v);
          setPicked(null);
          setError("");
        }}
      />
      <form onSubmit={submit} className="space-y-4">
        {source === "manual" ? (
          <>
            <Segmented label="Buy or sell" options={[["BUY", "Buy"], ["SELL", "Sell"]]} value={side} onChange={setSide} />
            <SymbolField picked={symbol} onPick={(h) => {
              setSymbol(h);
              if (h?.is_index && instrument === "EQUITY") setInstrument("FUTURES");
            }} />
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1.5 text-xs font-bold">
                <span>Type</span>
                <select className={inputCls} value={instrument} onChange={(e) => setInstrument(e.target.value)}>
                  <option value="EQUITY" disabled={symbol?.is_index}>Equity</option>
                  <option value="FUTURES">Futures</option>
                  <option value="OPTION">Option</option>
                </select>
              </label>
              <label className="block space-y-1.5 text-xs font-bold">
                <span>Timeframe</span>
                <select className={inputCls} value={f.timeframe} onChange={set("timeframe")}>
                  {["Intraday", "BTST", "Swing", "Positional"].map((t) => <option key={t}>{t}</option>)}
                </select>
              </label>
            </div>
            {instrument !== "EQUITY" && (
              <label className="block space-y-1.5 text-xs font-bold">
                <span>Contract{instrument === "FUTURES" && " (optional)"}</span>
                <input
                  className={inputCls}
                  maxLength={40}
                  required={instrument === "OPTION"}
                  placeholder={instrument === "OPTION" ? "Strike, CE or PE, expiry" : "Expiry month"}
                  value={f.contract}
                  onChange={set("contract")}
                />
              </label>
            )}
            <div className="grid grid-cols-3 gap-3">
              {price("entry", "Entry", true)}
              {price("stop_loss", "Stop loss")}
              {price("target", "Target")}
            </div>
          </>
        ) : (
          <>
            <SourceList key={source} source={source} picked={picked} onPick={setPicked} />
            {source === "journal" && (
              <label className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
                <input type="checkbox" checked={position} onChange={(e) => setPosition(e.target.checked)} />
                Also share my quantity and P&amp;L
              </label>
            )}
          </>
        )}
        <label className="block space-y-1.5 text-xs font-bold">
          <span>Note (optional)</span>
          <textarea className={inputCls} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <Notice>{error}</Notice>
        <Btn type="submit" className="w-full" disabled={busy || !ready}>
          {busy ? "Sharing…" : "Share trade"}
        </Btn>
      </form>
    </Dialog>
  );
}
