"use client";

import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, LineChart, Lock, MessageSquarePlus, Search, Send, Share2, Trash2, Users } from "lucide-react";
import { apiGet, apiPost, apiRequest } from "@/lib/api";
import { cn } from "@/lib/utils";
import { API, Avatar, Btn, ConfirmBtn, Notice, ROLE_LABEL, clock, day, inr, shortWhen, signedPct, usePolling } from "./shared";
import { JoinDialog, MembersDialog, NewChatDialog, NewGroupDialog } from "./dialogs";
import { ShareTradeDialog } from "./ShareTradeDialog";

const THREAD_MS = 4000;
const LIVE_MS = 15000;

const mergeById = (prev, next) => {
  const map = new Map(prev.map((m) => [m.id, m]));
  next.forEach((m) => map.set(m.id, m));
  return [...map.values()].sort((a, b) => a.id - b.id);
};

function TradeCard({ trade, live, marketOpen, time, onChart }) {
  const buy = trade.side === "BUY";
  const good = (n) => (n >= 0 ? "text-emerald-700 dark:text-emerald-400" : "text-rose-700 dark:text-rose-400");
  const rows = [
    ["Entry", inr(trade.entry)],
    trade.exit != null && ["Exit", inr(trade.exit)],
    trade.stop_loss != null && ["Stop loss", inr(trade.stop_loss)],
    trade.target != null && ["Target", inr(trade.target)],
    trade.risk_reward != null && ["Risk : reward", `1 : ${trade.risk_reward}`],
    trade.timeframe && ["Timeframe", trade.timeframe],
    trade.quantity != null && ["Quantity", trade.quantity.toLocaleString("en-IN")],
    trade.pnl != null && ["P&L", inr(trade.pnl)],
  ].filter(Boolean);
  return (
    <div className="bg-card border border-border rounded-2xl shadow-sm p-4 w-[290px] max-w-full text-left">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-black break-words">
            <span className={good(buy ? 1 : -1)}>{trade.side}</span> {trade.symbol}
          </p>
          <p className="text-[11px] text-muted-foreground font-semibold break-words">
            {[trade.instrument.charAt(0) + trade.instrument.slice(1).toLowerCase(), trade.contract, trade.status === "CLOSED" && "Closed"].filter(Boolean).join(" · ")}
          </p>
        </div>
        {trade.instrument === "EQUITY" && live && (
          <button type="button" onClick={onChart} aria-label={`Open chart for ${trade.symbol}`} className="p-2 rounded-full border border-border hover:bg-secondary cursor-pointer shrink-0">
            <LineChart className="h-4 w-4" />
          </button>
        )}
      </div>

      {live && (
        <div className="mt-3 bg-secondary/60 rounded-xl px-3 py-2 text-xs font-semibold">
          <div className="flex justify-between gap-2">
            <span className="text-muted-foreground">
              {live.underlying ? `${trade.symbol} price` : marketOpen ? "Current price" : "Last price"}
            </span>
            <span className="font-extrabold tabular-nums">{inr(live.cmp)}</span>
          </div>
          {live.move_pct != null && (
            <div className="flex justify-between gap-2 mt-1">
              <span className="text-muted-foreground">Since entry</span>
              <span className={cn("font-extrabold tabular-nums", good(live.move_pct))}>{signedPct(live.move_pct)}</span>
            </div>
          )}
          {live.progress_pct != null && (
            <div className="mt-2">
              <div className="relative h-1.5 rounded-full bg-gradient-to-r from-rose-500 via-slate-300 to-emerald-500 dark:via-slate-600">
                <span className="absolute -top-[3px] h-3 w-1 rounded bg-foreground -translate-x-1/2" style={{ left: `${live.progress_pct}%` }} />
              </div>
              <div className="flex justify-between text-[10px] text-muted-foreground mt-1">
                <span>Stop loss</span>
                <span>Target</span>
              </div>
            </div>
          )}
          {live.zone && <p className="mt-1 font-bold">{live.zone}</p>}
        </div>
      )}

      <dl className="mt-3 space-y-1.5 text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3">
            <dt className="text-muted-foreground font-semibold">{k}</dt>
            <dd className="font-extrabold tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
      {trade.note && <p className="mt-3 text-xs font-medium whitespace-pre-wrap break-words">{trade.note}</p>}
      <p className="mt-2 text-[10px] text-muted-foreground text-right">{time}</p>
    </div>
  );
}

function Thread({ room, onBack, onChanged, onGone, onLeft }) {
  const router = useRouter();
  const base = `${API}/rooms/${room.id}`;
  const [messages, setMessages] = useState(null);
  const [perms, setPerms] = useState(room.permissions);
  const [hasMore, setHasMore] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [live, setLive] = useState({ market_open: false, trades: {} });
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState(null);

  const lastId = useRef(0);
  const readId = useRef(0);
  const box = useRef(null);
  const stick = useRef(true); // keep to the newest message unless the reader scrolled up
  const keepFrom = useRef(null); // distance from the bottom while older messages are added

  const poll = useCallback(async () => {
    const first = lastId.current === 0;
    let d;
    try {
      d = await apiGet(`${base}/messages`, { params: first ? undefined : { after_id: lastId.current } });
    } catch (e) {
      if (e.status === 404) return onGone();
      throw e;
    }
    const gone = new Set(d.removed_ids);
    // Away so long that more than one page is new: restart from the newest page.
    const restart = !first && d.has_more;
    setMessages((prev) => {
      if (restart) return d.messages;
      const kept = (prev || []).filter((m) => !gone.has(m.id));
      if (prev && kept.length === prev.length && d.messages.every((m) => prev.some((p) => p.id === m.id))) return prev;
      return mergeById(kept, d.messages);
    });
    setPerms(d.permissions);
    if (first || restart) setHasMore(d.has_more);
    lastId.current = Math.max(lastId.current, ...d.messages.map((m) => m.id));
    const newest = Math.max(0, ...d.messages.filter((m) => !m.mine).map((m) => m.id));
    if (newest > readId.current) {
      await apiPost(`${base}/read`, { last_id: newest });
      readId.current = newest;
      onChanged();
    }
    return undefined;
  }, [base, onChanged, onGone]);
  usePolling(poll, THREAD_MS);

  const hasTrades = Boolean(messages?.some((m) => m.trade));
  const pollLive = useCallback(async () => setLive(await apiGet(`${base}/live`)), [base]);
  usePolling(pollLive, LIVE_MS, hasTrades);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    if (keepFrom.current != null) {
      el.scrollTop = el.scrollHeight - keepFrom.current;
      keepFrom.current = null;
    } else if (stick.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, live]);

  const added = (m) => {
    // lastId is left alone: the next poll still fetches anything that arrived before this.
    stick.current = true;
    setMessages((prev) => mergeById(prev || [], [m]));
    onChanged();
  };

  const send = async (e) => {
    e.preventDefault();
    const value = text.trim();
    if (!value || sending) return;
    setSending(true);
    setError("");
    setText("");
    try {
      added(await apiPost(`${base}/messages`, { text: value }));
    } catch (err) {
      setText((now) => now || value); // give the words back, nothing is lost
      setError(err.message);
    }
    setSending(false);
  };

  const remove = async (id) => {
    try {
      await apiRequest(`${base}/messages/${id}`, { method: "DELETE" });
      setMessages((prev) => prev.filter((m) => m.id !== id));
      onChanged();
    } catch (err) {
      setError(err.message);
    }
  };

  const older = async () => {
    setLoadingOlder(true);
    try {
      const d = await apiGet(`${base}/messages`, { params: { before_id: messages[0].id } });
      keepFrom.current = box.current.scrollHeight - box.current.scrollTop;
      setMessages((prev) => mergeById(prev, d.messages));
      setHasMore(d.has_more);
    } catch (err) {
      setError(err.message);
    }
    setLoadingOlder(false);
  };

  const group = room.kind === "group";
  return (
    <>
      <div className="p-3 sm:p-4 border-b border-border flex items-center gap-2.5 bg-card shrink-0">
        <button type="button" onClick={onBack} aria-label="Back to chats" className="md:hidden p-1.5 rounded-full hover:bg-secondary cursor-pointer">
          <ArrowLeft className="h-4 w-4" />
        </button>
        <Avatar name={room.name} group={group} />
        <div className="min-w-0 flex-1 text-left">
          <p className="text-sm font-extrabold truncate">{room.name}</p>
          <p className="text-[11px] text-muted-foreground font-semibold flex items-center gap-1">
            <Lock className="h-3 w-3 shrink-0" />
            {group ? `${room.member_count} ${room.member_count === 1 ? "member" : "members"} · You: ${ROLE_LABEL[room.role]}` : "Private chat"}
          </p>
        </div>
        {group && (
          <Btn kind="soft" onClick={() => setDialog("members")} aria-label="Members">
            <Users className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Members</span>
          </Btn>
        )}
        {perms.can_share && (
          <Btn onClick={() => setDialog("trade")}>
            <Share2 className="h-3.5 w-3.5" />
            Share trade
          </Btn>
        )}
      </div>

      <div
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
        className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 bg-secondary/10"
      >
        {!messages && <p className="text-xs text-muted-foreground font-semibold text-center py-8">Loading messages…</p>}
        {messages?.length === 0 && (
          <p className="text-xs text-muted-foreground font-semibold text-center py-8">
            {perms.can_share ? "Nothing shared yet. Share a trade or send a message to begin." : "Nothing shared yet."}
          </p>
        )}
        {hasMore && (
          <div className="text-center">
            <Btn kind="soft" disabled={loadingOlder} onClick={older}>
              {loadingOlder ? "Loading…" : "Show earlier messages"}
            </Btn>
          </div>
        )}
        {messages?.map((m, i) => {
          const newDay = i === 0 || day(messages[i - 1].sent_at) !== day(m.sent_at);
          return (
            <React.Fragment key={m.id}>
              {newDay && <p className="text-center text-[11px] font-bold text-muted-foreground py-1">{day(m.sent_at)}</p>}
              <div className={cn("group flex items-end gap-1.5", m.mine && "flex-row-reverse")}>
                <div className={cn("max-w-[85%] flex flex-col", m.mine ? "items-end" : "items-start")}>
                  {!m.mine && group && <span className="text-[11px] font-bold text-muted-foreground mb-1">{m.sender}</span>}
                  {m.trade ? (
                    <TradeCard
                      trade={m.trade}
                      live={live.trades[m.id]}
                      marketOpen={live.market_open}
                      time={clock(m.sent_at)}
                      onChart={() => router.push(`/stock/${encodeURIComponent(m.trade.symbol)}`)}
                    />
                  ) : (
                    <div className={cn("rounded-2xl px-3.5 py-2.5 text-xs font-semibold text-left shadow-sm", m.mine ? "bg-indigo-600 text-white" : "bg-card border border-border")}>
                      <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{m.text}</p>
                      <p className={cn("text-[10px] mt-1 text-right", m.mine ? "text-indigo-100" : "text-muted-foreground")}>{clock(m.sent_at)}</p>
                    </div>
                  )}
                </div>
                {m.can_remove && (
                  <ConfirmBtn
                    className="px-2 py-1.5 text-[11px] border-0"
                    confirmText="Remove for everyone"
                    aria-label={m.trade ? "Remove this trade" : "Remove this message"}
                    onConfirm={() => remove(m.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </ConfirmBtn>
                )}
              </div>
            </React.Fragment>
          );
        })}
      </div>

      {error && (
        <div className="px-3 pt-3 bg-card">
          <Notice>{error}</Notice>
        </div>
      )}
      {perms.can_share ? (
        <form onSubmit={send} className="p-3 border-t border-border bg-card flex gap-2 shrink-0">
          <input
            aria-label="Message"
            placeholder="Type a message"
            maxLength={2000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="flex-1 min-w-0 bg-secondary/60 rounded-xl py-2.5 px-4 text-xs font-semibold outline-none text-foreground placeholder-muted-foreground focus:ring-2 focus:ring-primary/40"
          />
          <Btn type="submit" disabled={sending || !text.trim()}>
            <Send className="h-3.5 w-3.5" />
            {sending ? "Sending…" : "Send"}
          </Btn>
        </form>
      ) : (
        <p className="p-3 border-t border-border bg-card text-xs font-semibold text-muted-foreground text-center">
          You have view-only access in this group.
        </p>
      )}

      {dialog === "trade" && (
        <ShareTradeDialog
          room={room}
          onClose={() => setDialog(null)}
          onShared={(m) => {
            setDialog(null);
            added(m);
          }}
        />
      )}
      {dialog === "members" && <MembersDialog room={{ ...room, permissions: perms }} onClose={() => setDialog(null)} onChanged={onChanged} onLeft={onLeft} />}
    </>
  );
}

/**
 * Trade Sharing tab. `overview` (chats, unread counts, invitations) is polled by
 * the parent so its badge also works while the other tab is open.
 */
export function TradeSharing({ overview, failed, refresh, inviteCode, onInviteUsed }) {
  const [activeId, setActiveId] = useState(null);
  const [query, setQuery] = useState("");
  const [dialog, setDialog] = useState(inviteCode ? "join" : null);
  const [notice, setNotice] = useState("");
  const [busyInvite, setBusyInvite] = useState(null);

  const rooms = overview?.rooms || [];
  const active = rooms.find((r) => r.id === activeId);
  // Removed from the open chat (or it was closed) while looking at it.
  const lost = activeId && overview && !failed && !active;
  const term = query.trim().toLowerCase();
  const shown = rooms.filter((r) => r.name.toLowerCase().includes(term));

  const closeDialog = () => {
    setDialog(null);
    onInviteUsed();
  };
  const open = async (id) => {
    closeDialog();
    setNotice("");
    await refresh();
    setActiveId(id);
  };
  const gone = useCallback(() => {
    refresh(); // the chat drops out of the list, which shows the notice below
  }, [refresh]);
  const left = () => {
    setActiveId(null);
    refresh();
  };

  const answer = async (inv, action) => {
    setBusyInvite(inv.id);
    setNotice("");
    try {
      const r = await apiPost(`${API}/invites/${inv.id}/${action}`);
      if (r.room_id) await open(r.room_id);
      else await refresh();
    } catch (e) {
      setNotice(e.message);
      refresh();
    }
    setBusyInvite(null);
  };

  return (
    <div className="bg-card rounded-2xl border border-border shadow-xl overflow-hidden flex flex-col md:flex-row h-[620px] w-full text-foreground font-sans">
      <div className={cn("w-full md:w-[320px] md:shrink-0 border-r border-border flex-col min-h-0 h-full", active ? "hidden md:flex" : "flex")}>
        <div className="p-4 border-b border-border space-y-3">
          <div className="text-left">
            <h4 className="text-sm font-extrabold">Trade Sharing</h4>
            <p className="text-[11px] text-muted-foreground font-semibold">Only members of a chat can see its trades</p>
          </div>
          <div className="flex gap-2">
            <Btn className="flex-1" onClick={() => setDialog("group")}>
              <Users className="h-3.5 w-3.5" />
              New group
            </Btn>
            <Btn kind="soft" className="flex-1" onClick={() => setDialog("chat")}>
              <MessageSquarePlus className="h-3.5 w-3.5" />
              Private chat
            </Btn>
          </div>
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="Search chats"
              placeholder="Search chats"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full bg-secondary/60 border border-border rounded-full py-2 pl-8 pr-3.5 text-xs font-semibold outline-none placeholder-muted-foreground focus:ring-2 focus:ring-primary/40"
            />
          </div>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto p-2 space-y-1">
          <Notice>{notice || (lost ? "That chat is closed or you are no longer a member." : failed ? "Could not reach the server. Trying again…" : "")}</Notice>
          {overview?.invites.map((inv) => (
            <div key={inv.id} className="border border-indigo-500/40 bg-indigo-500/10 rounded-2xl p-3 text-left space-y-2">
              <p className="text-xs font-semibold break-words">
                <b>{inv.invited_by}</b> invited you to <b>{inv.group}</b> ({ROLE_LABEL[inv.role]})
              </p>
              <div className="flex gap-2">
                <Btn className="flex-1" disabled={busyInvite === inv.id} onClick={() => answer(inv, "accept")}>
                  Accept
                </Btn>
                <Btn kind="soft" className="flex-1" disabled={busyInvite === inv.id} onClick={() => answer(inv, "decline")}>
                  Decline
                </Btn>
              </div>
            </div>
          ))}
          {!overview && !failed && <p className="text-xs text-muted-foreground font-semibold text-center py-6">Loading chats…</p>}
          {overview && !shown.length && (
            <p className="text-xs text-muted-foreground font-semibold text-center py-6 px-4">
              {rooms.length ? "No chat matches your search." : "No chats yet. Create a group or start a private chat to share your first trade."}
            </p>
          )}
          {shown.map((r) => (
            <button
              key={r.id}
              type="button"
              onClick={() => {
                setNotice("");
                setActiveId(r.id);
              }}
              aria-current={r.id === activeId}
              className={cn(
                "w-full flex items-center gap-3 p-3 rounded-2xl border text-left cursor-pointer",
                r.id === activeId ? "bg-secondary border-border" : "border-transparent hover:bg-secondary/60"
              )}
            >
              <Avatar name={r.name} group={r.kind === "group"} />
              <span className="min-w-0 flex-1">
                <span className="flex justify-between gap-2">
                  <span className="text-xs font-extrabold truncate">{r.name}</span>
                  <span className="text-[10px] text-muted-foreground font-semibold shrink-0">{shortWhen(r.last_at)}</span>
                </span>
                <span className="flex justify-between gap-2 mt-0.5">
                  <span className="text-[11px] text-muted-foreground font-semibold truncate">{r.last_preview || "Nothing shared yet"}</span>
                  {r.unread > 0 && (
                    <span className="shrink-0 min-w-4.5 h-4.5 px-1 rounded-full bg-indigo-600 text-white text-[10px] font-bold flex items-center justify-center" aria-label={`${r.unread} unread`}>
                      {r.unread > 99 ? "99+" : r.unread}
                    </span>
                  )}
                </span>
              </span>
            </button>
          ))}
        </div>
        <div className="p-2 border-t border-border">
          <Btn kind="ghost" className="w-full" onClick={() => setDialog("join")}>
            Join with an invitation code
          </Btn>
        </div>
      </div>

      <div className={cn("flex-1 flex-col min-w-0 min-h-0 h-full", active ? "flex" : "hidden md:flex")}>
        {active ? (
          <Thread key={active.id} room={active} onBack={() => setActiveId(null)} onChanged={refresh} onGone={gone} onLeft={left} />
        ) : (
          <div className="flex-1 flex items-center justify-center p-8">
            <p className="text-xs text-muted-foreground font-semibold text-center">Choose a chat to see its shared trades.</p>
          </div>
        )}
      </div>

      {dialog === "group" && <NewGroupDialog onClose={closeDialog} onOpen={open} />}
      {dialog === "chat" && <NewChatDialog onClose={closeDialog} onOpen={open} />}
      {dialog === "join" && <JoinDialog initialCode={inviteCode} onClose={closeDialog} onOpen={open} />}
    </div>
  );
}
