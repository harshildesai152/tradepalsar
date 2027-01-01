"use client";

import React, { useEffect, useId, useRef, useState } from "react";
import { Icon } from "./ui";
import { TICKER_STYLE } from "./IndexCards";

const Calendar = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="3.5" y="5" width="17" height="15.5" rx="3" /><path d="M3.5 10h17M8 2.8V6.5M16 2.8V6.5" />
  </svg>
);

/**
 * A drop-down with its own list, in place of the browser's. Focus stays on the
 * button and `active` is the row the keyboard or the pointer is on.
 * options: [{ value, title, sub?, note?, dim?, tile, face?, tag?, line? }]
 *   tile = the picture in the list, face = the one on the closed button,
 *   tag = the small mark beside the closed button's text, line = rule below the row.
 */
export function Picker({ label, value, options, onChange, className = "" }) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const root = useRef(null);
  const list = useRef(null);
  const typed = useRef({ text: "", at: 0 });
  const id = useId();
  const picked = Math.max(0, options.findIndex((o) => o.value === value));
  const at = Math.min(active, options.length - 1);
  const now = options[picked];

  useEffect(() => {
    if (!open) return undefined;
    // near the foot of the screen the page moves up just enough to show the list
    list.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const away = (e) => { if (!root.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const show = () => { setActive(picked); setOpen(true); };
  const choose = (i) => {
    setOpen(false);
    if (options[i].value !== value) onChange(options[i].value);
  };

  const onKeyDown = (e) => {
    const last = options.length - 1;
    const go = (i) => { e.preventDefault(); if (open) setActive(i); else show(); };
    if (e.key === "ArrowDown") go(Math.min(last, at + 1));
    else if (e.key === "ArrowUp") go(Math.max(0, at - 1));
    else if (e.key === "Home" && open) go(0);
    else if (e.key === "End" && open) go(last);
    else if (e.key === "Escape" && open) { e.preventDefault(); setOpen(false); }
    else if (e.key === "Tab") setOpen(false);
    else if ((e.key === "Enter" || e.key === " ") && open) { e.preventDefault(); choose(at); }
    else if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.metaKey && !e.altKey) {
      // typing jumps to the first row that starts with it, as in the browser's list
      const t = typed.current;
      t.text = (e.timeStamp - t.at < 700 ? t.text : "") + e.key.toLowerCase();
      t.at = e.timeStamp;
      const hit = options.findIndex((o) => o.title.toLowerCase().startsWith(t.text));
      if (hit >= 0) { if (!open) setOpen(true); setActive(hit); }
    }
  };

  return (
    <div ref={root} className={`pk ${className} ${open ? "open" : ""}`}>
      <button type="button" className="pk-btn" role="combobox" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        aria-controls={`${id}-list`} aria-activedescendant={open ? `${id}-${at}` : undefined}
        onClick={() => (open ? setOpen(false) : show())} onKeyDown={onKeyDown}>
        {now.face || now.tile}
        <span className="pk-now">{now.title}</span>
        {now.tag && <span className="pk-tag">{now.tag}</span>}
        <span className="pk-arrow"><Icon name="down" size={15} stroke={2.4} /></span>
      </button>
      {open && (
        <ul ref={list} className="pk-list" id={`${id}-list`} role="listbox" aria-label={label}>
          {options.map((o, i) => (
            <li key={o.value} id={`${id}-${i}`} role="option" aria-selected={i === picked}
              className={`pk-row ${i === at ? "at" : ""} ${i === picked ? "on" : ""} ${o.dim ? "dim" : ""} ${o.line ? "line" : ""}`}
              onPointerMove={() => { if (i !== at) setActive(i); }} onClick={() => choose(i)}>
              {o.tile}
              <span className="pk-txt"><b>{o.title}</b>{o.sub && <small>{o.sub}</small>}</span>
              {o.note && <span className="pk-note">{o.note}</span>}
              <svg className="pk-tick" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Which index the page shows, with the badges of the index cards. */
export function IndexPicker({ names, value, onChange }) {
  const options = names.map((name) => {
    const st = TICKER_STYLE[name];
    return {
      value: name, title: name,
      tile: <span className="pk-tile" style={{ color: "#fff", background: `linear-gradient(135deg, ${st.from}, ${st.to})` }}><Icon name={st.icon} size={15} stroke={2.3} /></span>,
    };
  });
  return <Picker label="Index" className="pk-index" value={value} options={options} onChange={onChange} />;
}

/** All expiries together, or one of them. `expiries` is the API's expiry_options. */
export function ExpiryPicker({ expiries, value, onChange }) {
  const face = <span className="pk-tile soft"><Calendar /></span>;
  const n = expiries.length;
  const options = [
    {
      value: "all", title: "All Expiries", sub: n ? `${n} expiries together` : null, tag: n || null, face,
      tile: <span className="pk-tile soft"><Icon name="layers" size={16} stroke={2.1} /></span>, line: n > 0,
    },
    ...expiries.map((o) => {
      const kind = o.type === "Expiry" ? "Last session" : o.type;
      const [day, month] = o.label.split(" ");
      return {
        value: o.expiry, title: o.label, sub: kind, tag: kind, face,
        note: o.has_data ? null : "No data yet", dim: !o.has_data,
        tile: <span className={`pk-day ${o.type === "Monthly" ? "month" : ""}`} aria-hidden="true"><i>{month}</i><b>{day}</b></span>,
      };
    }),
  ];
  return <Picker label="Expiry" className="pk-expiry" value={value} options={options} onChange={onChange} />;
}
