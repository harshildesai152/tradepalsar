"use client";

import React from "react";
import { Icon, fmtNum } from "./ui";

export const TICKER_STYLE = {
  "NIFTY 50": { icon: "trendUp", from: "#5b7cff", to: "#3b4fe0" },
  "BANK NIFTY": { icon: "bank", from: "#1fc28d", to: "#0a9367" },
  "SENSEX": { icon: "sensex", from: "#ff4d63", to: "#e01a3c" },
  "FINNIFTY": { icon: "coin", from: "#ff9a3d", to: "#f26b0f" },
};

export const INDEX_ORDER = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"];

function TickerCard({ name, d, active, onClick }) {
  const st = TICKER_STYLE[name] || TICKER_STYLE["NIFTY 50"];
  const has = d && d.price > 0;
  const known = has && d.change != null; // null = the feed has no previous close for it
  const chg = Number(d?.change) || 0;
  const pct = Number(d?.pct) || 0;
  const dir = !known || !chg ? "" : chg < 0 ? "dn" : "up";
  return (
    <button type="button" className={`tk ${active ? "on" : ""}`} onClick={onClick} aria-pressed={active}>
      <div className="tk-h">
        <span className="tk-badge" style={{ background: `linear-gradient(135deg, ${st.from}, ${st.to})` }}>
          <Icon name={st.icon} size={16} stroke={2.2} />
        </span>
        <span className="tk-name">{name}</span>
        <span className="tk-go"><Icon name="arrowRight" size={18} stroke={2.2} /></span>
      </div>
      <div className="tk-ltp num">{has ? fmtNum(d.price) : "—"}</div>
      <div className={`tk-chg num ${dir}`}>
        {!known ? "—" : !dir ? "0.00 (0.00%)" : <>{dir === "dn" ? "▼" : "▲"} {fmtNum(Math.abs(chg))} ({dir === "dn" ? "−" : "+"}{Math.abs(pct).toFixed(2)}%)</>}
      </div>
      <div className="tk-foot">
        <span>High <b className="mono">{has && d.high > 0 ? fmtNum(d.high) : "—"}</b></span>
        <span>Low <b className="mono">{has && d.low > 0 ? fmtNum(d.low) : "—"}</b></span>
      </div>
    </button>
  );
}

// Live index cards. Prices come from /api/indices + the /ws feed (see useIndexQuotes).
export function IndexCards({ indicesData, selectedIndex, onSelectIndex }) {
  return (
    <section className="tickers">
      {INDEX_ORDER.map((name) => (
        <TickerCard key={name} name={name} d={indicesData?.[name]} active={name === selectedIndex}
          onClick={() => onSelectIndex(name)} />
      ))}
    </section>
  );
}
