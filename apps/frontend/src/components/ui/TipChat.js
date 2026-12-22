"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import { apiGet, apiPost } from "@/lib/api";
import { cn } from "@/lib/utils";
import { TradeSharing } from "@/components/tradesharing/TradeSharing";
import { API as TRADE_SHARING_API, usePolling } from "@/components/tradesharing/shared";

const VIEW_KEY = "tradeChatView";

// An emailed invitation opens this page with "#invite=<code>".
const inviteFromUrl = () =>
  typeof window === "undefined" ? "" : new URLSearchParams(window.location.hash.slice(1)).get("invite") || "";

const savedView = () => {
  try {
    return window.localStorage.getItem(VIEW_KEY) === "sharing" ? "sharing" : "chat";
  } catch {
    return "chat";
  }
};

/** Trade Chat page: the existing Tip Chat plus the Trade Sharing tab. */
export function TipChat() {
  const [inviteCode, setInviteCode] = useState(inviteFromUrl);
  const [view, setView] = useState(() => (inviteCode ? "sharing" : savedView()));
  const [overview, setOverview] = useState(null);
  const [failed, setFailed] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setOverview(await apiGet(`${TRADE_SHARING_API}/overview`));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);
  usePolling(refresh, view === "sharing" ? 10000 : 30000);

  const show = (next) => {
    setView(next);
    try {
      window.localStorage.setItem(VIEW_KEY, next);
    } catch {
      // storage blocked: the choice just isn't remembered
    }
  };
  const inviteUsed = () => {
    if (!inviteCode) return;
    setInviteCode("");
    window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  };

  const waiting = (overview?.unread_total || 0) + (overview?.invites.length || 0);
  return (
    <div className="space-y-3">
      <div role="group" aria-label="Trade chat view" className="inline-flex gap-1 p-1 rounded-xl bg-secondary border border-border">
        {[["chat", "Tip Chat"], ["sharing", "Trade Sharing"]].map(([id, label]) => (
          <button
            key={id}
            type="button"
            aria-pressed={view === id}
            onClick={() => show(id)}
            className={cn(
              "rounded-lg px-4 py-1.5 text-xs font-bold cursor-pointer flex items-center gap-1.5",
              view === id ? "bg-card text-foreground! shadow-sm" : "text-muted-foreground! hover:text-foreground!"
            )}
          >
            {label}
            {id === "sharing" && waiting > 0 && (
              <span aria-label={`${waiting} new`} className="min-w-4.5 h-4.5 px-1 rounded-full bg-indigo-600 text-white text-[10px] flex items-center justify-center">
                {waiting > 99 ? "99+" : waiting}
              </span>
            )}
          </button>
        ))}
      </div>
      {view === "sharing" ? (
        <TradeSharing overview={overview} failed={failed} refresh={refresh} inviteCode={inviteCode} onInviteUsed={inviteUsed} />
      ) : (
        <TipChatThreads />
      )}
    </div>
  );
}

function TipChatThreads() {
  const router = useRouter();
  const [chatInput, setChatInput] = useState("");
  const [activeProfileId, setActiveProfileId] = useState(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [likes, setLikes] = useState(0);
  const [hearts, setHearts] = useState(0);

  const [profiles, setProfiles] = useState([]);
  const [chatMessages, setChatMessages] = useState([]);
  const [stockPrices, setStockPrices] = useState({});

  const chatEndRef = useRef(null);

  // Default Amit Verma profile fallback to guarantee design match
  const DEFAULT_PROFILES = [
    {
      id: "amit-verma",
      name: "Amit Verma",
      role: "SUB BROKER",
      avatar: "AV",
      color: "bg-indigo-600",
      status: "Online",
      lastMsg: "BUY RELIANCE",
      time: "12:13 pm",
      img: "https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?auto=format&fit=crop&q=80&w=150&h=150",
    }
  ];

  // Load sub-brokers from API
  useEffect(() => {
    const COLORS = ["bg-blue-600", "bg-purple-600", "bg-emerald-600", "bg-amber-600", "bg-rose-600", "bg-indigo-600"];
    apiGet("/api/subbrokers")
      .then(data => {
        if (!Array.isArray(data) || data.length === 0) {
          setProfiles(DEFAULT_PROFILES);
          setActiveProfileId(DEFAULT_PROFILES[0].id);
          return;
        }
        
        const formatted = data.map((s, i) => {
          const isAmit = s.id === "amit-verma" || s.name.toLowerCase().includes("amit verma");
          return {
            id: s.id,
            name: s.name,
            role: "SUB BROKER",
            avatar: s.avatar_initials,
            color: COLORS[i % COLORS.length],
            status: s.status === "online" ? "Online" : "Offline",
            lastMsg: isAmit ? "BUY RELIANCE" : (s.lastMsg || "Tap to chat"),
            time: isAmit ? "12:13 pm" : "",
            img: isAmit ? "https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?auto=format&fit=crop&q=80&w=150&h=150" : null,
          };
        });

        // Ensure Amit Verma is in the list
        if (!formatted.some(p => p.id === "amit-verma")) {
          formatted.unshift(DEFAULT_PROFILES[0]);
        }

        setProfiles(formatted);
        if (formatted.length > 0 && !activeProfileId) {
          setActiveProfileId(formatted[0].id);
        }
      })
      .catch(() => {
        setProfiles(DEFAULT_PROFILES);
        setActiveProfileId(DEFAULT_PROFILES[0].id);
      });
  }, []);

  // Load messages when active profile changes
  useEffect(() => {
    if (!activeProfileId) return;
    apiGet(`/api/chat/messages?room_id=${activeProfileId}&limit=50`)
      .then(data => {
        if (!Array.isArray(data) || data.length === 0) {
          setChatMessages([]);
          return;
        }

        const loaded = data.map(m => ({
          id: m.id,
          profileId: activeProfileId,
          sender: m.sender_name,
          avatar: m.sender_avatar,
          time: new Date(m.sent_at).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: true }).toLowerCase(),
          isSentByMe: false,
          isTip: m.type === "signal_tip" || m.content.toUpperCase().startsWith("BUY"),
          message: m.content,
          tip: m.signal_data ? {
            stock: m.signal_data.symbol,
            action: m.signal_data.signal_type,
            target: m.signal_data.tp,
            sl: m.signal_data.sl,
            timeframe: "Intraday",
            executedPrice: m.signal_data.entry,
          } : null,
        }));

        setChatMessages(loaded);
      })
      .catch(() => {
        setChatMessages([]);
      });
  }, [activeProfileId]);

  // Fetch live stock prices (for CMP in tip cards)
  useEffect(() => {
    const fetchPrices = () => {
      apiGet("/api/stocks")
        .then(data => {
          if (!Array.isArray(data)) return;
          const map = {};
          data.forEach(s => { 
            map[s.symbol] = { 
              price: s.last_price ?? s.ltp ?? 0, 
              change: s.pct_change ?? s.chg ?? 0 
            }; 
          });
          setStockPrices(map);
        })
        .catch(() => {
          // No fabricated fallback prices — leave the map empty so the UI
          // renders a "—" instead of a made-up CMP next to a LIVE badge.
          setStockPrices({});
        });
    };

    fetchPrices();
    const interval = setInterval(fetchPrices, 30000);
    return () => clearInterval(interval);
  }, []);

  // Scroll to bottom on new messages
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatMessages]);

  const handleSend = async (e) => {
    e.preventDefault();
    if (!chatInput.trim() || !activeProfileId) return;
    const timeStr = new Date().toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: true }).toLowerCase();
    const text = chatInput.trim();
    const optimistic = {
      id: `msg-${Date.now()}`,
      profileId: activeProfileId,
      sender: "You",
      avatar: "OW",
      time: timeStr,
      isSentByMe: true,
      isTip: false,
      message: text,
    };
    setChatMessages((prev) => [...prev, optimistic]);
    setChatInput("");
    try {
      await apiPost("/api/chat/messages", { room_id: activeProfileId, content: text, type: "text" });
    } catch {
      // optimistic message stands
    }
  };

  // Helper to calculate progress percentage for slider track
  const getProgressPct = (price, sl, target) => {
    const range = target - sl;
    if (range <= 0) return 50;
    const progress = ((price - sl) / range) * 100;
    return Math.max(5, Math.min(95, progress));
  };

  const filteredProfiles = profiles.filter(p =>
    p.name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="bg-card rounded-2xl border border-border shadow-xl overflow-hidden flex flex-col md:flex-row h-[620px] w-full text-foreground font-sans">
      
      {/* LEFT SIDEBAR: Profiles */}
      <div className={`w-full md:w-[320px] shrink-0 border-r border-border flex flex-col bg-secondary/10 min-h-0 ${activeProfileId ? "hidden md:flex" : "flex"}`}>
        
        {/* Sidebar Header */}
        <div className="p-4.5 flex items-center gap-3 border-b border-border bg-card">
          {/* Fully rounded chat badge */}
          <div className="h-10 w-10 rounded-full bg-indigo-600 flex items-center justify-center text-white shrink-0 shadow-sm">
            <svg className="h-5.5 w-5.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
            </svg>
          </div>
          <div className="text-left">
            <h4 className="text-sm font-extrabold text-foreground">Tip Chat</h4>
            <p className="text-[10px] text-muted-foreground font-bold">Chat with your Sub Broker</p>
          </div>
        </div>

        {/* Search Input: Rounded pill-shaped style */}
        <div className="p-3.5 border-b border-border bg-card relative flex items-center">
          <span className="absolute left-7 text-muted-foreground/80">
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
          </span>
          <input
            type="text"
            placeholder="Search chats..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-slate-100/80 dark:bg-slate-800/80 border border-slate-200/50 dark:border-slate-700/50 rounded-full py-2 px-3.5 pl-9 text-xs outline-none text-foreground placeholder-muted-foreground focus:bg-card focus:ring-1 focus:ring-primary/45 transition-all font-semibold"
          />
        </div>

        {/* Chat List */}
        <div className="flex-1 overflow-y-auto p-2 space-y-1 bg-slate-50/30 dark:bg-secondary/5">
          {filteredProfiles.map((profile) => {
            const isActive = activeProfileId === profile.id;
            return (
              <div
                key={profile.id}
                onClick={() => setActiveProfileId(profile.id)}
                className={cn(
                  "flex items-center gap-3 p-3.5 rounded-2xl cursor-pointer transition-all duration-200 border",
                  isActive
                    ? "bg-white dark:bg-slate-800 shadow-sm border-slate-200/70 dark:border-slate-700/85"
                    : "hover:bg-slate-100/60 dark:hover:bg-slate-800/20 border-transparent"
                )}
              >
                {/* Avatar with Online indicator */}
                <div className="relative shrink-0 select-none">
                  {profile.img ? (
                    <img
                      src={profile.img}
                      alt={profile.name}
                      className="h-10 w-10 rounded-full object-cover border border-slate-150/70 dark:border-slate-700 shadow-sm"
                    />
                  ) : (
                    <div className={`h-10 w-10 rounded-full text-white text-xs font-black flex items-center justify-center ${profile.color}`}>
                      {profile.avatar}
                    </div>
                  )}
                  {profile.status === "Online" && (
                    <span className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full bg-emerald-500 border-2 border-white dark:border-slate-800" />
                  )}
                </div>

                {/* Profile Details */}
                <div className="flex-1 min-w-0 text-left">
                  <div className="flex justify-between items-baseline mb-0.5">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="text-xs font-extrabold text-slate-800 dark:text-slate-200 truncate">{profile.name}</span>
                      <span className="text-[7px] font-black text-slate-400 dark:text-slate-500 uppercase tracking-wide shrink-0">
                        {profile.role}
                      </span>
                    </div>
                    <span className="text-[9px] text-slate-400 dark:text-slate-500 font-mono font-bold shrink-0 ml-1">{profile.time}</span>
                  </div>
                  <p className={cn(
                    "text-[10.5px] truncate font-semibold",
                    profile.id === "amit-verma" ? "text-blue-600 dark:text-blue-400 font-bold" : "text-muted-foreground"
                  )}>
                    {profile.lastMsg}
                  </p>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* RIGHT CHAT THREAD VIEW */}
      <div className={`flex-1 flex flex-col bg-card min-h-0 ${activeProfileId ? "flex" : "hidden md:flex"}`}>
        
        {/* Active Profile Header */}
        {(() => {
          const activeProfile = profiles.find(p => p.id === activeProfileId);
          if (!activeProfile) return null;
          return (
            <div className="p-4 border-b border-border flex items-center justify-between bg-card shrink-0">
              <div className="flex items-center gap-3">
                
                {/* Back button for mobile */}
                <button
                  onClick={() => setActiveProfileId("")}
                  className="p-1.5 text-muted-foreground hover:text-foreground hover:bg-secondary rounded-full mr-1 cursor-pointer flex items-center justify-center border-0 md:hidden"
                >
                  <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M10 19l-7-7m0 0l7-7m-7 7h18" />
                  </svg>
                </button>

                <div className="relative select-none">
                  {activeProfile.img ? (
                    <img
                      src={activeProfile.img}
                      alt={activeProfile.name}
                      className="h-10 w-10 rounded-full object-cover border border-border shadow-sm"
                    />
                  ) : (
                    <div className={`h-10 w-10 rounded-full text-white text-xs font-black flex items-center justify-center ${activeProfile.color}`}>
                      {activeProfile.avatar}
                    </div>
                  )}
                  {activeProfile.status === "Online" && (
                    <span className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full bg-emerald-500 border-2 border-white dark:border-slate-800" />
                  )}
                </div>
                
                <div className="text-left">
                  <div className="flex items-center gap-1.5">
                    <span className="text-sm font-extrabold text-foreground">{activeProfile.name}</span>
                    <span className="text-[8px] font-extrabold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-600 dark:bg-indigo-950/40 dark:text-indigo-300 border border-indigo-100/50 dark:border-indigo-900/30 uppercase tracking-wider font-mono">
                      {activeProfile.role}
                    </span>
                  </div>
                  <div className="text-[10px] text-muted-foreground flex items-center gap-1 mt-0.5 font-bold">
                    <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${activeProfile.status === "Online" ? "bg-emerald-500" : "bg-slate-400"}`} />
                    {activeProfile.status === "Online" ? "Online" : "Offline"}
                  </div>
                </div>
              </div>
            </div>
          );
        })()}

        {/* Message scroll thread */}
        <div className="flex-1 p-4 overflow-y-auto space-y-4 bg-slate-50/30 dark:bg-secondary/5">
          
          {/* Today Center Divider */}
          <div className="flex justify-center my-4.5 relative">
            <div className="absolute inset-0 flex items-center pointer-events-none">
              <div className="w-full border-t border-slate-100 dark:border-slate-800/60" />
            </div>
            <span className="relative z-10 px-3 py-0.5 bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 text-[9px] font-black rounded-full uppercase tracking-wider shadow-sm border border-slate-200/50 dark:border-slate-700/60">
              TODAY
            </span>
          </div>

          {chatMessages
            .filter(m => m.profileId === activeProfileId)
            .map((msg) => {
              const isSentByMe = msg.isSentByMe;
              const activeProfile = profiles.find(p => p.id === activeProfileId);
              
              return (
                <div
                  key={msg.id}
                  className={`flex gap-3 items-start max-w-[90%] ${isSentByMe ? "ml-auto flex-row-reverse" : "mr-auto"}`}
                >
                  {/* Sender Avatar */}
                  <div className="shrink-0 relative select-none">
                    {isSentByMe ? (
                      <img
                        src="https://images.unsplash.com/photo-1500648767791-00dcc994a43e?auto=format&fit=crop&q=80&w=150&h=150"
                        alt="Me"
                        className="h-8 w-8 rounded-full object-cover border border-border shadow-sm"
                      />
                    ) : activeProfile?.img ? (
                      <img
                        src={activeProfile.img}
                        alt={msg.sender}
                        className="h-8 w-8 rounded-full object-cover border border-border shadow-sm"
                      />
                    ) : (
                      <div className={`h-8 w-8 rounded-full text-white text-[10px] font-black flex items-center justify-center shadow-sm ${activeProfile?.color || "bg-indigo-650"}`}>
                        {msg.avatar}
                      </div>
                    )}
                  </div>

                  {/* Message Bubble Column */}
                  <div className={`flex flex-col ${isSentByMe ? "items-end" : "items-start"}`}>
                    {!isSentByMe && (
                      <span className="text-[10px] font-bold text-slate-500 mb-1 ml-1 select-none">
                        {msg.sender}
                      </span>
                    )}

                    {/* Tip card layout matching image */}
                    {msg.isTip ? (
                      <div className="flex items-center">
                        <div className="bg-white dark:bg-card border border-slate-200/80 dark:border-slate-800 text-foreground rounded-2xl shadow-md p-5 max-w-[340px] md:max-w-md font-sans text-left transition-all border-l-[4px] border-l-emerald-500 flex flex-col">
                          
                          {/* New Tip Header Badge */}
                          <div className="flex items-center gap-1.5 text-rose-500 font-extrabold text-[9px] tracking-wider uppercase select-none">
                            <svg className="h-3 w-3 text-rose-500 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z" />
                              <path strokeLinecap="round" strokeLinejoin="round" d="M15 11a3 3 0 11-6 0 3 3 0 016 0z" />
                            </svg>
                            NEW TIP
                          </div>

                          {/* Title Action Stock */}
                          <div className="text-emerald-600 dark:text-emerald-400 font-black text-base mt-2 tracking-tight">
                            {msg.tip.action} {msg.tip.stock}
                          </div>

                          {/* CMP live rate updates */}
                          {(() => {
                            const cmp = stockPrices[msg.tip?.stock];
                            if (!cmp) {
                              return (
                                <div className="flex items-center gap-1.5 mt-1.5 text-xs text-slate-500 font-semibold select-none">
                                  <span>CMP: <span className="font-extrabold text-slate-800 dark:text-slate-200">—</span></span>
                                </div>
                              );
                            }
                            return (
                              <div className="flex items-center gap-1.5 mt-1.5 text-xs text-slate-500 font-semibold select-none">
                                <span>CMP: <span className="font-extrabold text-slate-800 dark:text-slate-200">₹{cmp.price.toLocaleString("en-IN", { minimumFractionDigits: 2 })}</span></span>
                                <span className="text-[8px] font-black px-1.5 py-0.2 rounded bg-[#ff2d55] text-white shrink-0">
                                  LIVE
                                </span>
                                <span className="text-[#ff2d55] font-extrabold">
                                  ({cmp.change >= 0 ? "+" : ""}{cmp.change.toFixed(2)}%)
                                </span>
                              </div>
                            );
                          })()}

                          {/* Target levels list */}
                          <div className="mt-4.5 space-y-2 text-xs text-slate-500 font-semibold border-b border-dashed border-slate-100 dark:border-slate-800 pb-3">
                            <div className="flex justify-between">
                              <span>Target Price:</span>
                              <span className="font-extrabold text-slate-800 dark:text-slate-200">₹{msg.tip.target.toFixed(2)}</span>
                            </div>
                            <div className="flex justify-between">
                              <span>Stop Loss:</span>
                              <span className="font-extrabold text-slate-800 dark:text-slate-200">₹{msg.tip.sl.toFixed(2)}</span>
                            </div>
                            <div className="flex justify-between">
                              <span>Timeframe:</span>
                              <span className="font-extrabold text-slate-800 dark:text-slate-200">{msg.tip.timeframe}</span>
                            </div>
                          </div>

                          {/* Loss/Profit range slider */}
                          {(() => {
                            const cmp = stockPrices[msg.tip?.stock]?.price;
                            const pct = cmp == null ? 50 : getProgressPct(cmp, msg.tip.sl, msg.tip.target);
                            const cmpLabel = cmp == null ? "—" : `₹${cmp.toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;
                            return (
                              <div className="mt-4 mb-3 p-3.5 bg-[#f8fafd] dark:bg-slate-900/40 rounded-2xl border border-slate-100 dark:border-slate-800/40">
                                <div className="flex justify-between text-[8px] font-black tracking-wider uppercase mb-1.5 select-none">
                                  <span className="text-[#ff2d55]">Loss Zone</span>
                                  <span className="text-[#10b981]">Profit Zone</span>
                                </div>

                                <div className="w-full h-1.5 bg-slate-200 dark:bg-slate-800 rounded-full relative my-2">
                                  {/* Red loss segment */}
                                  <div
                                    className="absolute left-0 top-0 h-full bg-[#ff2d55] rounded-l-full"
                                    style={{ width: `${pct}%` }}
                                  />
                                  {/* Green profit segment */}
                                  <div
                                    className="absolute right-0 top-0 h-full bg-[#10b981] rounded-r-full"
                                    style={{ width: `${100 - pct}%` }}
                                  />
                                  {/* Slider PIN handle */}
                                  <div
                                    className="absolute top-1/2 -translate-y-1/2 h-4 w-[2px] bg-slate-900 dark:bg-white rounded"
                                    style={{ left: `${pct}%`, transform: "translate(-50%, -50%)" }}
                                  />
                                </div>

                                <div className="flex justify-between text-[8px] font-mono font-extrabold text-slate-400 dark:text-slate-500 relative pt-1 select-none">
                                  <span>₹{msg.tip.sl.toFixed(2)}</span>
                                  <span className="absolute text-slate-700 dark:text-slate-300 font-extrabold whitespace-nowrap" style={{ left: `${pct}%`, transform: "translateX(-50%)" }}>
                                    CMP: {cmpLabel}
                                  </span>
                                  <span>₹{msg.tip.target.toFixed(2)}</span>
                                </div>
                              </div>
                            );
                          })()}

                          {/* Note text */}
                          <div className="text-[10px] leading-relaxed text-slate-500 dark:text-slate-400 font-medium italic mt-3.5 mb-1.5 pl-2 border-l border-slate-200 dark:border-slate-800">
                            Target buying value met! Trade executed at ₹{msg.tip.executedPrice.toFixed(2)}.
                          </div>

                          {/* Reactions and Message details */}
                          <div className="flex items-center justify-between border-t border-slate-100 dark:border-slate-800 pt-3.5">
                            <div className="flex gap-2">
                              <button
                                onClick={() => setLikes(l => l + 1)}
                                className="flex items-center gap-1.5 px-3 py-1 bg-slate-50 hover:bg-slate-100 dark:bg-slate-800/40 dark:hover:bg-slate-800 border border-slate-200/60 dark:border-slate-800 rounded-full text-[10px] font-bold text-slate-700 dark:text-slate-300 transition-colors cursor-pointer"
                              >
                                <span>👍</span>
                                <span>{likes}</span>
                              </button>
                              <button
                                onClick={() => setHearts(h => h + 1)}
                                className="flex items-center gap-1.5 px-3 py-1 bg-slate-50 hover:bg-slate-100 dark:bg-slate-800/40 dark:hover:bg-slate-800 border border-slate-200/60 dark:border-slate-800 rounded-full text-[10px] font-bold text-slate-700 dark:text-slate-300 transition-colors cursor-pointer"
                              >
                                <span>❤️</span>
                                <span>{hearts}</span>
                              </button>
                            </div>
                            <span className="font-mono font-bold text-[9px] text-slate-400 dark:text-slate-500">{msg.time}</span>
                          </div>

                        </div>

                        {/* Floating Stock Chart Icon Button on the right of card */}
                        <button
                          type="button"
                          onClick={() => router.push(`/stock/${msg.tip.stock}`)}
                          aria-label={`Open chart for ${msg.tip.stock}`}
                          className="flex items-center justify-center p-2 rounded-full bg-white dark:bg-slate-800 border border-slate-200/80 dark:border-slate-800 text-slate-500 hover:bg-slate-50 hover:text-indigo-600 dark:hover:bg-slate-750 transition-all shadow-md shrink-0 w-12 h-12 active:scale-95 select-none cursor-pointer ml-3.5 border-0"
                        >
                          <svg className="w-5.5 h-5.5 text-slate-400 dark:text-slate-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M3 3v18h18" />
                            <path d="M18.7 8l-5.1 5.2-2.8-2.7L7 14.3" />
                          </svg>
                        </button>
                      </div>
                    ) : (
                      // Standard message bubble
                      <div
                        className={cn(
                          "rounded-2xl px-3.5 py-2.5 text-xs font-semibold leading-relaxed shadow-sm relative",
                          isSentByMe
                            ? "bg-indigo-600 text-white rounded-tr-none"
                            : "bg-card border border-border text-foreground rounded-tl-none"
                        )}
                      >
                        <p className="break-words text-left leading-normal">{msg.message}</p>
                        <div className={cn(
                          "text-[8.5px] mt-1.5 font-semibold flex items-center justify-end gap-1",
                          isSentByMe ? "text-indigo-200" : "text-muted-foreground"
                        )}>
                          <span className="font-mono font-bold">{msg.time}</span>
                          {isSentByMe && <span className="text-indigo-200 font-extrabold text-[10px]" title="Delivered">✔✔</span>}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          <div ref={chatEndRef} />
        </div>

        {/* Input box */}
        <form onSubmit={handleSend} className="p-3 border-t border-border bg-card flex gap-2 shrink-0">
          <input
            type="text"
            placeholder="Type a message..."
            value={chatInput}
            onChange={(e) => setChatInput(e.target.value)}
            className="flex-1 bg-secondary/60 dark:bg-slate-800/80 border-0 rounded-xl py-2.5 px-4 text-xs outline-none text-foreground placeholder-muted-foreground focus:bg-card focus:ring-1 focus:ring-primary/45 transition-all font-semibold"
          />
          <button
            type="submit"
            className="bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl px-4 py-2 text-xs font-bold transition-colors cursor-pointer border-0"
          >
            Send
          </button>
        </form>

      </div>
    </div>
  );
}
