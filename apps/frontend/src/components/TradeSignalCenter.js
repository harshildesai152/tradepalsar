"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";

// List of simulated stocks with base prices
const INITIAL_STOCKS = {
  RELIANCE: { name: "RELIANCE", price: 2450.00, prevPrice: 2450.00, change: 1.45 },
  HDFCBANK: { name: "HDFCBANK", price: 1620.00, prevPrice: 1620.00, change: -0.85 },
  TCS: { name: "TCS", price: 3850.00, prevPrice: 3850.00, change: 0.95 },
  INFY: { name: "INFY", price: 1540.00, prevPrice: 1540.00, change: -1.20 },
  SBIN: { name: "SBIN", price: 830.00, prevPrice: 830.00, change: 2.10 },
  TATAMOTORS: { name: "TATA MOTORS", price: 1022.45, prevPrice: 1022.45, change: 0.85 }
};

// List of simulated users who can "view" signals
const SIMULATED_USERS = [
  { name: "Amit Sharma", email: "amit.sharma@niftyflow.com", avatar: "AS", color: "bg-blue-500", device: "Desktop (Chrome / Windows)" },
  { name: "Priya Patel", email: "priya.patel@quantrade.io", avatar: "PP", color: "bg-purple-500", device: "Mobile (Safari / iPhone)" },
  { name: "Rahul Verma", email: "rahul.v@indiabull.co.in", avatar: "RV", color: "bg-emerald-500", device: "Tablet (Safari / iPad)" },
  { name: "Sneha Reddy", email: "sneha.reddy@hyderacapital.com", avatar: "SR", color: "bg-amber-500", device: "Mobile (Chrome / Android)" },
  { name: "Vikram Malhotra", email: "vikram.m@wealthbuild.in", avatar: "VM", color: "bg-rose-500", device: "Desktop (Safari / macOS)" },
  { name: "Neha Gupta", email: "neha.g@fintactics.com", avatar: "NG", color: "bg-indigo-500", device: "Desktop (Firefox / Ubuntu)" },
  { name: "Rajesh Iyer", email: "rajesh.iyer@alphatrade.com", avatar: "RI", color: "bg-teal-500", device: "Mobile (Chrome / iOS)" }
];

// List of profiles inside the Tip Chat sidebar
const CHAT_PROFILES = [
  { id: "amit-verma", name: "Amit Verma", role: "Sub Broker", avatar: "AV", color: "bg-blue-600", status: "Online", lastMsg: "Strong support at 1000 levels.", time: "09:44 AM", img: "https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?auto=format&fit=crop&q=80&w=150&h=150" }
];

export function TradeSignalCenter() {
  const [mounted, setMounted] = useState(false);
  const [stocks, setStocks] = useState(INITIAL_STOCKS);
  const [signals, setSignals] = useState([]);

  // Form State
  const [selectedStock, setSelectedStock] = useState("RELIANCE");
  const [buyingValueInput, setBuyingValueInput] = useState("2450.00");
  const [slInput, setSlInput] = useState("2401.00"); // Default 2% SL
  const [tpInput, setTpInput] = useState("2572.50"); // Default 5% TP



  // Dialog / Modal for viewed users details
  const [viewedModalSignal, setViewedModalSignal] = useState(null);

  // Popup Toast Notification
  const [toast, setToast] = useState(null);

  // Dynamic Island States
  const [islandExpanded, setIslandExpanded] = useState(true); // Open by default on the left
  const [islandActiveSignal, setIslandActiveSignal] = useState(null); // Displays signal in left Island

  // Floating Dynamic Island States (triggered when target is hit)
  const [showFloatingIsland, setShowFloatingIsland] = useState(false);
  const [floatingExpanded, setFloatingExpanded] = useState(false);
  const [floatingSignal, setFloatingSignal] = useState(null);

  // Chat States
  const [chatInput, setChatInput] = useState("");
  const [activeProfileId, setActiveProfileId] = useState("amit-verma");
  const [searchQuery, setSearchQuery] = useState("");
  const [chatMessages, setChatMessages] = useState([
    // Messages for Amit Verma direct chat
    {
      id: "msg-init-2",
      profileId: "amit-verma",
      sender: "Amit Verma",
      avatar: "AV",
      color: "bg-blue-600",
      time: "12:13 pm",
      isSentByMe: false,
      tip: {
        stock: "RELIANCE",
        action: "BUY",
        cmp: 2468.04,
        change: 0.74,
        target: 2572.50,
        sl: 2401.00,
        timeframe: "Intraday",
        notes: "Target buying value met! Trade executed at ₹2449.41.",
        likes: 0,
        hearts: 0,
        type: "EXECUTED"
      }
    },
    // Seed messages for other chats
    {
      id: "msg-init-3",
      profileId: "rahul-mehta",
      sender: "Rahul Mehta",
      avatar: "RM",
      color: "bg-purple-600",
      time: "10:15 AM",
      isSentByMe: false,
      message: "Hey Amit, any updates on Reliance?"
    },
    {
      id: "msg-init-4",
      profileId: "sanjay-kumar",
      sender: "Sanjay Kumar",
      avatar: "SK",
      color: "bg-emerald-600",
      time: "09:40 AM",
      isSentByMe: false,
      message: "Ok"
    },
    {
      id: "msg-init-5",
      profileId: "pooja-singh",
      sender: "Pooja Singh",
      avatar: "PS",
      color: "bg-amber-600",
      time: "09:39 AM",
      isSentByMe: false,
      message: "Noted"
    },
    {
      id: "msg-init-6",
      profileId: "vikram-joshi",
      sender: "Vikram Joshi",
      avatar: "VJ",
      color: "bg-rose-600",
      time: "09:38 AM",
      isSentByMe: false,
      message: "Done"
    }
  ]);
  const chatEndRef = useRef(null);
  const chatContainerRef = useRef(null);
  const tipChatSectionRef = useRef(null);

  // Get last message info dynamically for each chat profile
  const getProfileLastMsg = (profileId) => {
    const profileMsgs = chatMessages.filter((m) => m.profileId === profileId);
    if (profileMsgs.length > 0) {
      const lastMsg = profileMsgs[profileMsgs.length - 1];
      return {
        message: lastMsg.tip ? `${lastMsg.tip.action} ${stocks[lastMsg.tip.stock]?.name || lastMsg.tip.stock}` : lastMsg.message,
        time: lastMsg.time
      };
    }
    const defaultProfile = CHAT_PROFILES.find((p) => p.id === profileId);
    return {
      message: defaultProfile?.lastMsg || "",
      time: defaultProfile?.time || ""
    };
  };

  const filteredProfiles = CHAT_PROFILES.filter((profile) =>
    profile.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    profile.role.toLowerCase().includes(searchQuery.toLowerCase())
  );

  // Render Expanded Dynamic Island content in premium black theme matching the Tip Card design
  const renderExpandedIsland = (sig) => {
    const targetSig = sig || {
      stock: "RELIANCE",
      title: "Monitoring Setup",
      price: stocks.RELIANCE.price,
      target: 2572.50,
      sl: 2401.00,
      timeframe: "Intraday",
      notes: "Stress relief setup. Watch key levels closely!"
    };
    const liveStock = stocks[targetSig.stock];
    const currentVal = liveStock ? liveStock.price : targetSig.price;
    const currentChg = liveStock ? liveStock.change : 1.45;
    const isUp = currentChg >= 0;
    const targetLevel = targetSig.target || targetSig.tp || targetSig.buyingValue || 0;
    const pct = getProgressPct(currentVal, targetSig.sl, targetLevel);

    return (
      <div className="flex flex-col h-full w-full text-zinc-300 animate-fade-in font-sans text-left justify-between select-none">
        {/* Top Tag and Waveform Equalizer */}
        <div className="flex items-center justify-between shrink-0">
          <div className="flex items-center gap-1 text-rose-500 font-black text-[9px] tracking-wider uppercase">
            <svg className="h-3.5 w-3.5 text-rose-500 shrink-0" fill="currentColor" viewBox="0 0 20 20">
              <path fillRule="evenodd" d="M10 2a1 1 0 011 1v1.323l3.945 1.185a1 1 0 01.636 1.34l-2.223 5.556a1 1 0 01-.636.635L8 14.225V18a1 1 0 11-2 0v-4.17l-3.328-1.11a1 1 0 01-.636-.635l-2.223-5.556a1 1 0 01.636-1.34L6 4.323V3a1 1 0 011-1h3zm-2 4.417V9.75a1 1 0 102 0V6.417l-2-.6z" clipRule="evenodd" />
            </svg>
            NEW TIP
          </div>

          <div className="flex items-center gap-[2px] h-3.5 mr-1 shrink-0">
            <span className="w-[1.5px] bg-emerald-400 rounded-full h-2.5 animate-wave-bar" style={{ animationDelay: "0.1s", animationDuration: "1s" }} />
            <span className="w-[1.5px] bg-emerald-400 rounded-full h-3.5 animate-wave-bar" style={{ animationDelay: "0.3s", animationDuration: "1.4s" }} />
            <span className="w-[1.5px] bg-emerald-400 rounded-full h-2 animate-wave-bar" style={{ animationDelay: "0.5s", animationDuration: "0.8s" }} />
            <span className="w-[1.5px] bg-emerald-400 rounded-full h-3 animate-wave-bar" style={{ animationDelay: "0.2s", animationDuration: "1.1s" }} />
          </div>
        </div>

        {/* Main Title Setup */}
        <div className="text-emerald-400 font-extrabold text-sm mt-1 tracking-tight shrink-0">
          BUY {stocks[targetSig.stock]?.name || targetSig.stock}
        </div>

        {/* Live Ticker info */}
        <div className="flex items-center gap-1.5 mt-0.5 text-[9.5px] text-zinc-350 font-semibold shrink-0">
          <span>CMP: <span className="font-extrabold text-white">₹{currentVal.toFixed(2)}</span></span>
          <span className={`text-[7.5px] font-black px-1.5 py-0.2 rounded shrink-0 ${isUp ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-900/30' : 'bg-rose-950/80 text-rose-450 border border-rose-900/30'}`}>
            LIVE
          </span>
          <span className={isUp ? "text-emerald-400 font-extrabold" : "text-rose-450 font-extrabold"}>
            ({isUp ? "+" : ""}{currentChg.toFixed(2)}%)
          </span>
        </div>

        {/* Info list */}
        <div className="mt-2 space-y-1 text-[10px] text-zinc-400 font-semibold shrink-0">
          <div className="flex justify-between">
            <span>Target Price:</span>
            <span className="font-extrabold text-white">₹{targetLevel.toFixed(2)}</span>
          </div>
          <div className="flex justify-between">
            <span>Stop Loss:</span>
            <span className="font-extrabold text-white">₹{targetSig.sl.toFixed(2)}</span>
          </div>
          <div className="flex justify-between">
            <span>Timeframe:</span>
            <span className="font-extrabold text-zinc-200">{targetSig.timeframe || "Intraday"}</span>
          </div>
        </div>

        {/* Slider Graphic */}
        <div className="mt-3 mb-2.5 p-2 bg-zinc-900/50 rounded-xl border border-zinc-800 shrink-0">
          <div className="flex justify-between text-[7px] font-black tracking-wider uppercase mb-0.5">
            <span className="text-rose-500">Loss Zone</span>
            <span className="text-emerald-500">Profit Zone</span>
          </div>

          <div className="w-full h-1 bg-zinc-850 rounded-full relative my-1.5">
            <div
              className="absolute left-0 top-0 h-full bg-rose-500 rounded-l-full"
              style={{ width: `${pct}%` }}
            />
            <div
              className="absolute right-0 top-0 h-full bg-emerald-500 rounded-r-full"
              style={{ width: `${100 - pct}%` }}
            />
            <div
              className="absolute top-1/2 -translate-y-1/2 h-3.5 w-1 bg-white rounded shadow-md"
              style={{ left: `${pct}%`, transform: "translate(-50%, -50%)" }}
            />
          </div>

          <div className="flex justify-between text-[7.5px] font-mono font-extrabold text-zinc-500">
            <span>₹{targetSig.sl.toFixed(2)}</span>
            <span className="text-emerald-400 font-extrabold">CMP: ₹{currentVal.toFixed(2)}</span>
            <span>₹{targetLevel.toFixed(2)}</span>
          </div>
        </div>

        {/* Notes */}
        <div className="text-[9.5px] leading-normal text-zinc-400 font-medium italic border-l border-zinc-800 pl-2 py-0.5 truncate shrink-0">
          {targetSig.notes || "Live setup active in market registry."}
        </div>

        <p className="text-[7.5px] text-zinc-600 font-bold mt-2 text-center shrink-0">
          Click to collapse Dynamic Island
        </p>
      </div>
    );
  };

  // Initialize client component and seed some initial historic signals
  useEffect(() => {
    setMounted(true);

    // Seed initial signals for demonstration
    const seedSignals = [
      {
        id: "seed-1",
        date: new Date(Date.now() - 3600000 * 2.5).toLocaleDateString("en-IN"),
        time: new Date(Date.now() - 3600000 * 2.5).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
        stock: "TCS",
        buyingValue: 3840.00,
        sl: 3760.00,
        tp: 4000.00,
        status: "EXECUTED",
        executionPrice: 3839.45,
        executionTime: new Date(Date.now() - 3600000 * 2.3).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
        views: [
          { ...SIMULATED_USERS[0], timestamp: new Date(Date.now() - 3600000 * 2.4).toLocaleTimeString() },
          { ...SIMULATED_USERS[1], timestamp: new Date(Date.now() - 3600000 * 2.2).toLocaleTimeString() },
          { ...SIMULATED_USERS[3], timestamp: new Date(Date.now() - 3600000 * 2.1).toLocaleTimeString() }
        ]
      },
      {
        id: "seed-2",
        date: new Date(Date.now() - 3600000 * 6).toLocaleDateString("en-IN"),
        time: new Date(Date.now() - 3600000 * 6).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
        stock: "INFY",
        buyingValue: 1560.00,
        sl: 1530.00,
        tp: 1610.00,
        status: "SL_HIT",
        executionPrice: 1560.00,
        executionTime: new Date(Date.now() - 3600000 * 5.8).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
        views: [
          { ...SIMULATED_USERS[2], timestamp: new Date(Date.now() - 3600000 * 5.9).toLocaleTimeString() },
          { ...SIMULATED_USERS[4], timestamp: new Date(Date.now() - 3600000 * 5.5).toLocaleTimeString() }
        ]
      }
    ];
    setSignals(seedSignals);
  }, []);

  // Update inputs whenever selected stock changes
  const handleStockChange = (stockName) => {
    setSelectedStock(stockName);
    const stockPrice = stocks[stockName].price;
    setBuyingValueInput(stockPrice.toFixed(2));
    setSlInput((stockPrice * 0.98).toFixed(2));
    setTpInput((stockPrice * 1.05).toFixed(2));
  };

  // Helper preset calculator
  const applyPreset = (slPct, tpPct) => {
    const buyVal = parseFloat(buyingValueInput) || stocks[selectedStock].price;
    setSlInput((buyVal * (1 - slPct / 100)).toFixed(2));
    setTpInput((buyVal * (1 + tpPct / 100)).toFixed(2));
  };

  // Chat update simulation
  useEffect(() => {
    if (!mounted) return;

    const interval = setInterval(() => {
      if (activeProfileId === "amit-verma") return;
      if (Math.random() > 0.85) {
        const randUser = SIMULATED_USERS[Math.floor(Math.random() * SIMULATED_USERS.length)];
        const timeStr = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
        const comments = [
          "Fired my limit order! 🚀",
          "Is anyone else tracking Reliance?",
          "Nice setups today.",
          "Target looks clean.",
          "Fingers crossed for this trigger!",
          "Volume looks high on TCS right now.",
          "Let's see if SL holds.",
          "Solid gains on that last TCS setup!",
          "Dynamic Island notification is so clean here!"
        ];
        const newMsg = {
          id: `msg-${Date.now()}-${Math.random()}`,
          profileId: activeProfileId,
          sender: randUser.name,
          avatar: randUser.avatar,
          color: randUser.color,
          time: timeStr,
          message: comments[Math.floor(Math.random() * comments.length)],
          isSentByMe: false
        };
        setChatMessages(prev => [...prev, newMsg]);
      }
    }, 4500);

    return () => clearInterval(interval);
  }, [mounted, activeProfileId]);

  // Loop simulator island expanded state continuously
  useEffect(() => {
    if (!mounted) return;
    const interval = setInterval(() => {
      setIslandExpanded((prev) => !prev);
    }, 4000);
    return () => clearInterval(interval);
  }, [mounted]);

  // Scroll chat container to bottom when messages update or active profile changes
  useEffect(() => {
    const timer = setTimeout(() => {
      if (chatContainerRef.current) {
        chatContainerRef.current.scrollTo({
          top: chatContainerRef.current.scrollHeight,
          behavior: "smooth"
        });
      }
    }, 100);

    return () => clearTimeout(timer);
  }, [chatMessages, activeProfileId]);

  const appendSystemMessage = (text) => {
    if (activeProfileId === "amit-verma") return;
    const timeStr = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
    setChatMessages((prev) => [
      ...prev,
      {
        id: `sys-${Date.now()}-${Math.random()}`,
        profileId: activeProfileId,
        sender: "SYSTEM ALERT",
        avatar: "⚙️",
        color: "bg-zinc-850 text-yellow-400 border border-yellow-500/20",
        time: timeStr,
        message: text,
        isSystem: true
      }
    ]);
  };

  const triggerFloatingIsland = (sig, triggerPrice, type) => {
    const signalData = {
      stock: sig.stock,
      title: type === "EXECUTION" ? "Buy Setup Executed" : type === "SL_HIT" ? "Stop Loss Hit ⚠️" : "Take Profit Met 🚀",
      price: triggerPrice,
      target: type === "EXECUTION" ? sig.buyingValue : type === "SL_HIT" ? sig.sl : sig.tp,
      sl: sig.sl,
      tp: sig.tp,
      type
    };

    setIslandActiveSignal(signalData);
    setFloatingSignal(signalData);

    // Hide left-side expanded details (collapse it)
    setIslandExpanded(false);

    // Display floating island
    setShowFloatingIsland(true);
    setFloatingExpanded(false);

    // Expand floating island after a brief delay
    setTimeout(() => {
      setFloatingExpanded(true);
    }, 600);

    // Auto-close sequence
    setTimeout(() => {
      setFloatingExpanded(false);
      setTimeout(() => {
        setShowFloatingIsland(false);
        // Expand the left-side island back to open by default
        setIslandExpanded(true);
      }, 500);
    }, 8000);
  };

  // Compute progress percentage between SL and TP
  const getProgressPct = (price, sl, tp) => {
    const range = tp - sl;
    if (range <= 0) return 50;
    const progress = ((price - sl) / range) * 100;
    return Math.max(5, Math.min(95, progress));
  };

  const handleReactionClick = (msgId, reactionType) => {
    setChatMessages(prev => prev.map(msg => {
      if (msg.id === msgId && msg.tip) {
        return {
          ...msg,
          tip: {
            ...msg.tip,
            likes: reactionType === "like" ? msg.tip.likes + 1 : msg.tip.likes,
            hearts: reactionType === "heart" ? msg.tip.hearts + 1 : msg.tip.hearts
          }
        };
      }
      return msg;
    }));
  };

  const handleSendChatMessage = (e) => {
    e.preventDefault();
    if (!chatInput.trim()) return;

    const timeStr = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
    const newMsg = {
      id: `msg-${Date.now()}-${Math.random()}`,
      profileId: activeProfileId,
      sender: activeProfileId === "amit-verma" ? "Rahul Mehta" : "Owner (You)",
      avatar: activeProfileId === "amit-verma" ? "RM" : "OW",
      color: activeProfileId === "amit-verma" ? "bg-purple-600" : "bg-primary text-primary-foreground",
      time: timeStr,
      isSentByMe: true,
      message: chatInput.trim()
    };

    setChatMessages((prev) => [...prev, newMsg]);
    setChatInput("");

    // Simulate an auto-reply after 1.5 seconds
    const currentProfileId = activeProfileId;
    setTimeout(() => {
      const activeProfile = CHAT_PROFILES.find(p => p.id === currentProfileId);
      if (activeProfile && currentProfileId !== "broadcast") {
        const replies = [
          "Got it, looking into this setup.",
          "Perfect, let me check the charts.",
          "Thanks for the update!",
          "Agreed, support holds strong.",
          "I will follow this signal closely."
        ];
        const replyMsg = {
          id: `msg-${Date.now()}-${Math.random()}`,
          profileId: currentProfileId,
          sender: activeProfile.name,
          avatar: activeProfile.avatar,
          color: activeProfile.color,
          time: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }),
          isSentByMe: false,
          message: replies[Math.floor(Math.random() * replies.length)]
        };
        setChatMessages((prev) => [...prev, replyMsg]);
      }
    }, 1500);
  };

  // Show a visual Toast notification
  const showToast = useCallback((message) => {
    setToast(message);
    setTimeout(() => {
      setToast(null);
    }, 4500);
  }, []);

  // Execute a pending signal
  const executeSignal = useCallback((signalId, triggerPrice) => {
    setSignals((prev) =>
      prev.map((sig) => {
        if (sig.id === signalId) {
          const timestamp = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

          showToast(`🔔 SIGNAL TRIGGERED: ${sig.stock} hit target of ₹${sig.buyingValue.toFixed(2)}! Trade Executed.`);

          triggerFloatingIsland(sig, triggerPrice, "EXECUTION");
          appendSystemMessage(`🔔 ${sig.stock} BUY target met! Executed at ₹${triggerPrice.toFixed(2)}. SL: ₹${sig.sl.toFixed(2)} | TP: ₹${sig.tp.toFixed(2)}.`);

          // Update Tip Card in chat
          setChatMessages((prevMsgs) =>
            prevMsgs.map((msg) => {
              if (msg.tip && msg.tip.stock === sig.stock && msg.tip.type === "PENDING") {
                return {
                  ...msg,
                  tip: {
                    ...msg.tip,
                    type: "EXECUTED",
                    notes: `Target buying value met! Trade executed at ₹${triggerPrice.toFixed(2)}.`
                  }
                };
              }
              return msg;
            })
          );

          setTimeout(() => {
            if (activeProfileId === "amit-verma") return;
            const randUser = SIMULATED_USERS[Math.floor(Math.random() * SIMULATED_USERS.length)];
            const timeStr = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
            setChatMessages(prev => [
              ...prev,
              {
                id: `msg-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`,
                profileId: activeProfileId,
                sender: randUser.name,
                avatar: randUser.avatar,
                color: randUser.color,
                time: timeStr,
                message: `Just got the Dynamic Island notification! Position on ${sig.stock} is live. 🔥`,
                isSentByMe: false
              }
            ]);
          }, 2000);

          return {
            ...sig,
            status: "EXECUTED",
            executionPrice: triggerPrice,
            executionTime: timestamp
          };
        }
        return sig;
      })
    );
  }, [showToast, triggerFloatingIsland, appendSystemMessage, activeProfileId]);

  // Exit an executed signal (SL or TP)
  const triggerExit = useCallback((signalId, exitType, triggerPrice) => {
    setSignals((prev) =>
      prev.map((sig) => {
        if (sig.id === signalId) {
          const exitText = exitType === "SL_HIT" ? "STOP LOSS HIT" : "TAKE PROFIT HIT";
          const exitValue = exitType === "SL_HIT" ? sig.sl : sig.tp;

          showToast(`⚠️ ${sig.stock} ${exitText} at ₹${exitValue.toFixed(2)}! Position Closed.`);

          triggerFloatingIsland(sig, triggerPrice, exitType);
          appendSystemMessage(`⚠️ POSITION CLOSED: ${sig.stock} hit ${exitType === "SL_HIT" ? "Stop Loss" : "Take Profit"} at ₹${exitValue.toFixed(2)}.`);

          // Update Tip Card in chat
          setChatMessages((prevMsgs) =>
            prevMsgs.map((msg) => {
              if (msg.tip && msg.tip.stock === sig.stock && msg.tip.type === "EXECUTED") {
                return {
                  ...msg,
                  tip: {
                    ...msg.tip,
                    type: exitType,
                    notes: `Position closed! ${exitType === "SL_HIT" ? "Stop Loss" : "Take Profit"} hit at ₹${triggerPrice.toFixed(2)}.`
                  }
                };
              }
              return msg;
            })
          );

          setTimeout(() => {
            if (activeProfileId === "amit-verma") return;
            const randUser = SIMULATED_USERS[Math.floor(Math.random() * SIMULATED_USERS.length)];
            const timeStr = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
            setChatMessages(prev => [
              ...prev,
              {
                id: `msg-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`,
                profileId: activeProfileId,
                sender: randUser.name,
                avatar: randUser.avatar,
                color: randUser.color,
                time: timeStr,
                message: exitType === "SL_HIT"
                  ? `Managed risk on ${sig.stock}. Closed at SL ₹${sig.sl.toFixed(2)}.`
                  : `Target profit hit for ${sig.stock}! Secured gains at ₹${sig.tp.toFixed(2)}! 🎉`,
                isSentByMe: false
              }
            ]);
          }, 2500);

          return {
            ...sig,
            status: exitType
          };
        }
        return sig;
      })
    );
  }, [showToast, triggerFloatingIsland, appendSystemMessage, activeProfileId]);

  // Live Price Ticking and Target Matching Simulation Loop
  useEffect(() => {
    if (!mounted) return;

    const interval = setInterval(() => {
      // 1. Tick prices for all stocks
      setStocks((prevStocks) => {
        const nextStocks = {};
        Object.keys(prevStocks).forEach((stockKey) => {
          const stock = prevStocks[stockKey];
          // Random drift between -0.4% and +0.4%
          const changePct = (Math.random() - 0.485) * 0.003;
          const priceDiff = stock.price * changePct;
          const nextPrice = Math.max(10, parseFloat((stock.price + priceDiff).toFixed(2)));
          const totalChange = parseFloat((((nextPrice - INITIAL_STOCKS[stockKey].price) / INITIAL_STOCKS[stockKey].price) * 100).toFixed(2));

          nextStocks[stockKey] = {
            ...stock,
            prevPrice: stock.price,
            price: nextPrice,
            change: totalChange
          };
        });
        return nextStocks;
      });

      // 2. Randomly simulate viewer views for active signals (10% chance per tick)
      if (Math.random() > 0.88) {
        setSignals((prevSignals) => {
          if (prevSignals.length === 0) return prevSignals;

          // Select a random signal
          const randSigIndex = Math.floor(Math.random() * prevSignals.length);
          const signal = prevSignals[randSigIndex];

          // Select a random user who hasn't viewed yet (or just any random user)
          const randUser = SIMULATED_USERS[Math.floor(Math.random() * SIMULATED_USERS.length)];
          const alreadyViewed = signal.views.some(v => v.email === randUser.email);

          if (!alreadyViewed) {
            const updatedSignals = [...prevSignals];
            updatedSignals[randSigIndex] = {
              ...signal,
              views: [
                ...signal.views,
                { ...randUser, timestamp: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) }
              ]
            };
            return updatedSignals;
          }
          return prevSignals;
        });
      }
    }, 1500);

    return () => clearInterval(interval);
  }, [mounted]);

  // Monitor stock prices against trade setups for triggering
  useEffect(() => {
    if (!mounted) return;

    // Check signals against current prices
    signals.forEach((sig) => {
      const stockKey = sig.stock;
      const currentPrice = stocks[stockKey].price;
      const prevPrice = stocks[stockKey].prevPrice;

      if (sig.status === "PENDING") {
        // If current price hits or crosses the buying value
        // We detect a crossover between prevPrice and currentPrice
        const hitBuyingValue =
          (prevPrice <= sig.buyingValue && currentPrice >= sig.buyingValue) ||
          (prevPrice >= sig.buyingValue && currentPrice <= sig.buyingValue) ||
          Math.abs(currentPrice - sig.buyingValue) / sig.buyingValue < 0.0005;

        if (hitBuyingValue) {
          executeSignal(sig.id, currentPrice);
        }
      } else if (sig.status === "EXECUTED") {
        // Check if hit SL
        const hitSL = currentPrice <= sig.sl;
        // Check if hit TP
        const hitTP = currentPrice >= sig.tp;

        if (hitSL) {
          triggerExit(sig.id, "SL_HIT", currentPrice);
        } else if (hitTP) {
          triggerExit(sig.id, "TP_HIT", currentPrice);
        }
      }
    });
  }, [stocks, signals]);

  // Callback utilities are defined above



  // Add a new signal set by the owner
  const handleSetSignal = (e) => {
    e.preventDefault();
    const buyVal = parseFloat(buyingValueInput);
    const slVal = parseFloat(slInput);
    const tpVal = parseFloat(tpInput);

    if (isNaN(buyVal) || isNaN(slVal) || isNaN(tpVal)) {
      alert("Please enter valid numeric parameters.");
      return;
    }

    if (slVal >= buyVal) {
      alert("Stop Loss must be lower than the Buying Value for a Buy setup.");
      return;
    }

    if (tpVal <= buyVal) {
      alert("Take Profit must be higher than the Buying Value for a Buy setup.");
      return;
    }

    const newSignal = {
      id: `sig-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`,
      date: new Date().toLocaleDateString("en-IN"),
      time: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      stock: selectedStock,
      buyingValue: buyVal,
      sl: slVal,
      tp: tpVal,
      status: "PENDING",
      executionPrice: null,
      executionTime: null,
      views: []
    };

    setSignals((prev) => [newSignal, ...prev]);
    showToast(`🚀 New Trade Setup for ${selectedStock} Broadcasted! Waiting for target ₹${buyVal.toFixed(2)}.`);

    setIslandActiveSignal({
      stock: selectedStock,
      title: "Monitoring Setup",
      price: stocks[selectedStock].price,
      target: buyVal,
      sl: slVal,
      tp: tpVal,
      type: "PENDING"
    });

    // Automatically send a live Tip Card to the active chat log
    const newTipMsg = {
      id: `msg-${Date.now()}-${Math.random()}`,
      profileId: activeProfileId,
      sender: "Amit Verma",
      avatar: "AV",
      color: "bg-blue-600",
      time: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }),
      isSentByMe: false,
      tip: {
        stock: selectedStock,
        action: "BUY",
        cmp: stocks[selectedStock].price,
        change: stocks[selectedStock].change,
        target: tpVal,
        sl: slVal,
        timeframe: "Intraday",
        notes: `Signal broadcasted for ${selectedStock}. Watch levels closely!`,
        likes: 0,
        hearts: 0,
        type: "PENDING"
      }
    };
    setChatMessages((prev) => [...prev, newTipMsg]);

    // Smoothly scroll the window to the Tip Chat / Subscriber Room section
    setTimeout(() => {
      tipChatSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 100);
  };

  // Delete a signal
  const handleDeleteSignal = (id) => {
    setSignals((prev) => prev.filter((sig) => sig.id !== id));
  };

  // Manual Trigger to simulate a user view
  const handleSimulateView = (signalId) => {
    // Select a random user
    const randUser = SIMULATED_USERS[Math.floor(Math.random() * SIMULATED_USERS.length)];
    const timestamp = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

    setSignals((prev) =>
      prev.map((sig) => {
        if (sig.id === signalId) {
          const alreadyViewed = sig.views.some(v => v.email === randUser.email);
          if (alreadyViewed) {
            // Pick another user or override timestamp
            return {
              ...sig,
              views: sig.views.map(v => v.email === randUser.email ? { ...v, timestamp } : v)
            };
          } else {
            return {
              ...sig,
              views: [...sig.views, { ...randUser, timestamp }]
            };
          }
        }
        return sig;
      })
    );

    showToast(`👁️ simulated view: ${randUser.name} viewed the signal.`);
  };

  if (!mounted) {
    return (
      <div className="w-full py-20 flex justify-center items-center text-muted-foreground">
        <span className="animate-spin h-6 w-6 border-2 border-primary border-t-transparent rounded-full mr-2" />
        Loading Trade Signal Center...
      </div>
    );
  }

  return (
    <section className="relative w-full bg-white py-16 md:py-24 z-20">

      {/* Keyframe animations for Equalizer Waveform */}
      <style dangerouslySetInnerHTML={{
        __html: `
          @keyframes wave-grow {
            0%, 100% { transform: scaleY(0.35); }
            50% { transform: scaleY(1); }
          }
          .animate-wave-bar {
            animation: wave-grow 1.2s ease-in-out infinite;
            transform-origin: bottom;
          }
        `
      }} />

      {/* FLOATING TOP-CENTER DYNAMIC ISLAND */}


      {/* Toast Alert Popups */}
      {toast && (
        <div className="fixed bottom-6 right-6 z-50 max-w-md w-full bg-slate-900 dark:bg-slate-950 text-white rounded-xl shadow-2xl p-4 border border-primary/40 animate-bounce duration-300 flex items-start gap-3">
          <div className="h-6 w-6 rounded-full bg-primary/20 flex items-center justify-center text-primary shrink-0">
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
            </svg>
          </div>
          <div className="flex-1">
            <div className="text-xs font-bold text-slate-300 uppercase tracking-wider">System Broadcast Triggered</div>
            <div className="text-sm font-semibold mt-0.5 text-slate-100">{toast}</div>
          </div>
          <button onClick={() => setToast(null)} className="text-slate-400 hover:text-white transition-colors cursor-pointer">
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
      )}

      <div className="max-w-7xl mx-auto px-4 relative z-20">

        {/* Section Header */}
        <div className="text-center mb-12 max-w-2xl mx-auto">
          <span className="inline-flex items-center gap-2 rounded-full border border-primary/20 bg-primary/5 px-3.5 py-1 text-xs font-bold uppercase tracking-wider text-primary">
            <span className="h-1.5 w-1.5 rounded-full bg-primary animate-ping" />
            Live Dispatch Engine
          </span>
          <h2 className="mt-4 text-balance text-3xl font-extrabold tracking-tight text-foreground sm:text-4xl">
            Trade Signal Center
          </h2>
          <p className="mt-3 text-sm text-muted-foreground">
            Set automated trade triggers. As soon as the asset price crosses the target threshold, our server fires high-priority signals to all subscriber devices in real-time.
          </p>
        </div>

        {/* Live Ticker Bar */}
        <div className="grid grid-cols-2 sm:grid-cols-6 gap-3 mb-10">
          {Object.keys(stocks).map((key) => {
            const stock = stocks[key];
            const isUp = stock.price >= stock.prevPrice;
            const pctChange = stock.change;

            return (
              <div
                key={key}
                className="bg-card/70 border border-border rounded-xl p-3 flex flex-col justify-between backdrop-blur-sm shadow-sm transition-all duration-300 hover:shadow-md hover:border-primary/25 cursor-pointer"
                onClick={() => handleStockChange(key)}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-muted-foreground">{stock.name}</span>
                  <span className={`inline-flex items-center gap-0.5 text-[10px] font-bold px-1.5 py-0.5 rounded-full ${pctChange >= 0 ? "bg-emerald-500/10 text-emerald-600" : "bg-rose-500/10 text-rose-600"
                    }`}>
                    {pctChange >= 0 ? "▲" : "▼"} {Math.abs(pctChange)}%
                  </span>
                </div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className="text-base font-black font-mono tracking-tight text-foreground">
                    ₹{stock.price.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                  </span>
                  <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${isUp ? "bg-emerald-500 animate-pulse" : "bg-rose-500 animate-pulse"
                    }`} />
                </div>
              </div>
            );
          })}
        </div>

        {/* Row 1: Left Set Trade Setup Form, Right Signals Broadcast Registry Table */}
        <div className="grid grid-cols-1 lg:grid-cols-[1.1fr_2fr] gap-8 items-start mb-8">

          {/* LEFT: Set Trade Signal Form */}
          <div className="bg-card/90 backdrop-blur-md rounded-2xl border border-border p-6 shadow-xl relative overflow-hidden">
            {/* Card Header Background Glow */}
            <div className="absolute top-0 right-0 w-24 h-24 bg-primary/5 rounded-full blur-2xl pointer-events-none" />

            <h3 className="text-lg font-bold text-foreground flex items-center gap-2 mb-4">
              <svg className="h-5 w-5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
              </svg>
              Set Trade Setup
            </h3>

            <form onSubmit={handleSetSignal} className="space-y-4">
              {/* Stock Selector */}
              <div>
                <label className="block text-[11px] font-bold text-muted-foreground uppercase tracking-wider mb-1.5">Asset / Stock</label>
                <select
                  value={selectedStock}
                  onChange={(e) => handleStockChange(e.target.value)}
                  className="w-full bg-slate-100/80 dark:bg-slate-800/80 border border-border rounded-xl px-3 py-2.5 text-sm font-semibold outline-none focus:border-primary/50 text-foreground transition-colors"
                >
                  {Object.keys(stocks).map((key) => (
                    <option key={key} value={key}>{stocks[key].name} (₹{stocks[key].price.toFixed(2)})</option>
                  ))}
                </select>
              </div>

              {/* Current Live Info Display */}
              <div className="bg-slate-50 dark:bg-slate-800/30 rounded-xl p-3 border border-border/60 flex items-center justify-between">
                <span className="text-xs text-muted-foreground font-semibold">Ticking Live Price</span>
                <span className="text-sm font-black font-mono text-primary flex items-center gap-1.5">
                  ₹{stocks[selectedStock].price.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                  <span className="h-2 w-2 rounded-full bg-emerald-500 animate-ping shrink-0" />
                </span>
              </div>

              {/* Target Price / Buying Value */}
              <div>
                <label className="block text-[11px] font-bold text-muted-foreground uppercase tracking-wider mb-1.5">Buying Value (Trigger Price)</label>
                <div className="relative rounded-xl shadow-sm">
                  <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                    <span className="text-muted-foreground text-sm font-bold">₹</span>
                  </div>
                  <input
                    type="number"
                    step="0.05"
                    value={buyingValueInput}
                    onChange={(e) => setBuyingValueInput(e.target.value)}
                    className="block w-full pl-7 pr-3 py-2.5 text-sm bg-slate-100/50 dark:bg-slate-800/50 border border-border rounded-xl text-foreground font-semibold font-mono outline-none focus:bg-card focus:border-primary/60 transition-all"
                    placeholder="Enter Target"
                  />
                </div>
              </div>

              {/* Stop Loss (SL) & Take Profit (TP) */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-[11px] font-bold text-rose-500 uppercase tracking-wider mb-1.5">Stop Loss (SL)</label>
                  <div className="relative rounded-xl shadow-sm">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                      <span className="text-rose-400 text-sm font-semibold">₹</span>
                    </div>
                    <input
                      type="number"
                      step="0.05"
                      value={slInput}
                      onChange={(e) => setSlInput(e.target.value)}
                      className="block w-full pl-7 pr-2 py-2 text-sm bg-slate-100/50 dark:bg-slate-800/50 border border-border rounded-xl text-foreground font-semibold font-mono outline-none focus:bg-card focus:border-rose-400/50 transition-all"
                      placeholder="SL Level"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-bold text-emerald-500 uppercase tracking-wider mb-1.5">Take Profit (TP)</label>
                  <div className="relative rounded-xl shadow-sm">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                      <span className="text-emerald-400 text-sm font-semibold">₹</span>
                    </div>
                    <input
                      type="number"
                      step="0.05"
                      value={tpInput}
                      onChange={(e) => setTpInput(e.target.value)}
                      className="block w-full pl-7 pr-2 py-2 text-sm bg-slate-100/50 dark:bg-slate-800/50 border border-border rounded-xl text-foreground font-semibold font-mono outline-none focus:bg-card focus:border-emerald-400/50 transition-all"
                      placeholder="TP Level"
                    />
                  </div>
                </div>
              </div>

              {/* Presets Row */}
              <div>
                <span className="block text-[10px] font-bold text-muted-foreground uppercase tracking-wider mb-2">Setup Levels Presets:</span>
                <div className="grid grid-cols-3 gap-1.5">
                  <button
                    type="button"
                    onClick={() => applyPreset(1, 3)}
                    className="px-2 py-1.5 text-[10px] font-extrabold rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-primary/10 hover:text-primary transition-all text-slate-600 dark:text-slate-300 border border-border/80 cursor-pointer"
                  >
                    SL -1% | TP +3%
                  </button>
                  <button
                    type="button"
                    onClick={() => applyPreset(2, 5)}
                    className="px-2 py-1.5 text-[10px] font-extrabold rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-primary/10 hover:text-primary transition-all text-slate-600 dark:text-slate-300 border border-border/80 cursor-pointer"
                  >
                    SL -2% | TP +5%
                  </button>
                  <button
                    type="button"
                    onClick={() => applyPreset(5, 10)}
                    className="px-2 py-1.5 text-[10px] font-extrabold rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-primary/10 hover:text-primary transition-all text-slate-600 dark:text-slate-300 border border-border/80 cursor-pointer"
                  >
                    SL -5% | TP +10%
                  </button>
                </div>
              </div>

              {/* Submit Action */}
              <button
                type="submit"
                className="w-full bg-primary text-primary-foreground hover:bg-primary/90 font-bold text-sm py-3 px-4 rounded-xl transition-all duration-200 shadow-md shadow-primary/20 flex items-center justify-center gap-2 cursor-pointer mt-2"
              >
                <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M15.59 14.37a6 6 0 01-5.84 7.38v-4.8m5.84-2.58a14.98 14.98 0 006.16-12.12A14.98 14.98 0 009.61 1.89a14.98 14.98 0 00-6.16 12.12c0 2.5 1.02 4.77 2.68 6.42l4.8-4.8" />
                </svg>
                Broadcast Trade Setup
              </button>
            </form>
          </div>

          {/* RIGHT: Active & Historical Trade Signal Registry Table */}
          <div className="bg-card/90 backdrop-blur-md rounded-2xl border border-border shadow-xl overflow-hidden flex flex-col min-h-[580px]">
            {/* Header and Summary stats */}
            <div className="p-6 border-b border-border flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
              <div>
                <h3 className="text-lg font-extrabold text-foreground flex items-center gap-2">
                  <svg className="h-5 w-5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M3 10h18M3 14h18m-9-4v8m-7 0h14a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" />
                  </svg>
                  Signals Broadcast Registry
                </h3>
                <p className="text-xs text-muted-foreground font-semibold mt-0.5">List of live, pending and closed trade trigger dispatches</p>
              </div>

              {/* Counts */}
              <div className="flex gap-2">
                <span className="px-2.5 py-1 rounded-lg bg-amber-500/10 text-amber-600 text-xs font-black flex items-center gap-1 border border-amber-500/20">
                  {signals.filter(s => s.status === "PENDING").length} Pending
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-emerald-500/10 text-emerald-600 text-xs font-black flex items-center gap-1 border border-emerald-500/20">
                  {signals.filter(s => s.status === "EXECUTED").length} Active
                </span>
              </div>
            </div>

            {/* Table Area */}
            <div className="flex-1 overflow-x-auto">
              {signals.length === 0 ? (
                <div className="h-[400px] flex flex-col items-center justify-center text-muted-foreground gap-3">
                  <svg className="h-10 w-10 text-slate-300" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
                  </svg>
                  <span className="text-sm font-bold">No Signals Broadcasted Yet</span>
                  <p className="text-xs max-w-xs text-center">Use the form on the left to set up a new buying target, stop-loss and profit target signal.</p>
                </div>
              ) : (
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-border bg-slate-50/50 dark:bg-slate-800/10 text-[10px] uppercase font-bold text-muted-foreground tracking-wider">
                      <th className="py-3 px-4">Date & Time</th>
                      <th className="py-3 px-4">Asset Setup</th>
                      <th className="py-3 px-4">Target Levels</th>
                      <th className="py-3 px-4">Status</th>
                      <th className="py-3 px-4">User Views</th>
                      <th className="py-3 px-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {signals.map((sig) => {
                      const currentPrice = stocks[sig.stock]?.price || 0;

                      // Status styling helper
                      const getStatusBadge = (status) => {
                        switch (status) {
                          case "PENDING":
                            return (
                              <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-500 border border-amber-200 dark:border-amber-500/20">
                                <span className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse" />
                                PENDING
                              </span>
                            );
                          case "EXECUTED":
                            return (
                              <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-500 border border-emerald-200 dark:border-emerald-500/20">
                                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-ping" />
                                EXECUTED
                              </span>
                            );
                          case "SL_HIT":
                            return (
                              <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-500 border border-rose-200 dark:border-rose-500/20">
                                STOP LOSS HIT
                              </span>
                            );
                          case "TP_HIT":
                            return (
                              <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-blue-50 text-blue-600 dark:bg-blue-500/10 dark:text-blue-500 border border-blue-200 dark:border-blue-500/20">
                                TAKE PROFIT HIT
                              </span>
                            );
                          default:
                            return status;
                        }
                      };

                      return (
                        <tr key={sig.id} className="hover:bg-slate-50/40 dark:hover:bg-slate-800/10 transition-colors">
                          {/* Date and Time */}
                          <td className="py-4 px-4 font-semibold text-xs leading-normal">
                            <div className="text-foreground">{sig.date}</div>
                            <div className="text-[10px] text-muted-foreground">{sig.time}</div>
                          </td>

                          {/* Asset Info */}
                          <td className="py-4 px-4 font-semibold text-xs leading-normal">
                            <div className="text-foreground font-black text-sm">{sig.stock}</div>
                            <div className="text-[10px] text-muted-foreground font-mono mt-0.5">
                              Live: ₹{currentPrice.toFixed(2)}
                            </div>
                          </td>

                          {/* Target levels */}
                          <td className="py-4 px-4 font-semibold text-xs leading-normal font-mono">
                            <div className="text-foreground flex items-center gap-1.5">
                              <span className="text-[10px] text-muted-foreground font-semibold">Buying Value:</span>
                              <span className="font-bold text-slate-800 dark:text-slate-100">₹{sig.buyingValue.toFixed(2)}</span>
                            </div>
                            <div className="flex items-center gap-3 text-[10px] mt-0.5">
                              <span className="text-rose-500 font-semibold">SL: ₹{sig.sl.toFixed(2)}</span>
                              <span className="text-emerald-500 font-semibold">TP: ₹{sig.tp.toFixed(2)}</span>
                            </div>
                            {sig.executionPrice && (
                              <div className="text-[9px] text-muted-foreground font-semibold mt-1">
                                Executed at: ₹{sig.executionPrice.toFixed(2)} ({sig.executionTime})
                              </div>
                            )}
                          </td>

                          {/* Status */}
                          <td className="py-4 px-4 text-xs font-semibold">
                            {getStatusBadge(sig.status)}
                          </td>

                          {/* User Views */}
                          <td className="py-4 px-4 text-xs font-semibold">
                            <div className="flex items-center gap-2">
                              {/* Avatar group */}
                              <div
                                className="flex -space-x-2 overflow-hidden cursor-pointer"
                                onClick={() => setViewedModalSignal(sig)}
                              >
                                {sig.views.slice(0, 3).map((v, i) => (
                                  <div
                                    key={i}
                                    title={`${v.name} (${v.email})`}
                                    className={`inline-block h-6.5 w-6.5 rounded-full text-white text-[9px] font-black border-2 border-card flex items-center justify-center ${v.color}`}
                                  >
                                    {v.avatar}
                                  </div>
                                ))}
                                {sig.views.length > 3 && (
                                  <div
                                    title="View all details"
                                    className="inline-block h-6.5 w-6.5 rounded-full bg-slate-100 border-2 border-card flex items-center justify-center text-[8px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                                  >
                                    +{sig.views.length - 3}
                                  </div>
                                )}
                              </div>

                              {/* Badge triggers views modal */}
                              <button
                                onClick={() => setViewedModalSignal(sig)}
                                className="text-[10px] text-primary hover:underline font-bold cursor-pointer"
                              >
                                {sig.views.length} {sig.views.length === 1 ? "view" : "views"}
                              </button>
                            </div>
                          </td>

                          {/* Action Buttons */}
                          <td className="py-4 px-4 text-right">
                            <div className="flex items-center justify-end gap-1.5">
                              {/* View Reader Logs Button */}
                              <button
                                onClick={() => setViewedModalSignal(sig)}
                                title="View Reader Log"
                                className="p-1.5 rounded-lg border border-border bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-500 hover:text-foreground cursor-pointer transition-colors"
                              >
                                <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                                </svg>
                              </button>

                              {/* Delete Signal Button */}
                              <button
                                onClick={() => handleDeleteSignal(sig.id)}
                                title="Delete Signal"
                                className="p-1.5 rounded-lg border border-border bg-slate-50 dark:bg-slate-800 hover:bg-rose-50 dark:hover:bg-rose-950/20 text-slate-400 hover:text-rose-600 cursor-pointer transition-colors"
                              >
                                <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                                </svg>
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>

        </div>

        {/* Row 2: Left Dynamic Island Notification, Right Subscriber Room */}
        <div ref={tipChatSectionRef} className="grid grid-cols-1 lg:grid-cols-[1.1fr_2fr] gap-8 items-start">

          {/* DYNAMIC ISLAND NOTIFICATION PREVIEW (Open by default, Collapsible) */}
          <div className="bg-card/90 backdrop-blur-md rounded-2xl border border-border p-6 shadow-xl relative overflow-hidden flex flex-col items-center">
            {/* Card Header Background Glow */}
            <div className="absolute top-0 right-0 w-20 h-20 bg-primary/5 rounded-full blur-xl pointer-events-none" />

            <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider mb-4 self-start flex items-center gap-2">
              <svg className="h-4.5 w-4.5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M10.5 1.5H13.5M10.5 22.5H13.5M19.5 5.25V18.75C19.5 19.9926 18.4926 21 17.25 21H6.75C5.50736 21 4.5 19.9926 4.5 18.75V5.25C4.5 4.00736 5.50736 3 6.75 3H17.25C18.4926 3 19.5 4.00736 19.5 5.25Z" />
              </svg>
              Dynamic Island Notification
            </h3>

            {/* Island Box */}
            <div
              onClick={() => setIslandExpanded(!islandExpanded)}
              className={`bg-black text-white cursor-pointer select-none shadow-2xl overflow-hidden transition-all duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] border border-zinc-800 flex flex-col ${islandExpanded
                ? "w-full max-w-[360px] h-[340px] rounded-[36px] p-5"
                : "w-48 h-10 rounded-full py-2 px-4 flex items-center justify-between"
                }`}
            >
              {islandExpanded ? (
                renderExpandedIsland(islandActiveSignal)
              ) : (
                // Collapsed Island Preview (Image 1 mockup style)
                <div className="flex items-center justify-between w-full h-full text-zinc-100 animate-fade-in font-sans">
                  <div className="flex items-center gap-1.5">
                    <div className="h-5 w-5 rounded bg-zinc-800 flex items-center justify-center text-zinc-100 scale-90">
                      <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M9 17.25v1.007a3 3 0 01-.879 2.122L7.5 21h9l-.621-.621A3 3 0 0115 18.257V17.25m6-12V15a2.25 2.25 0 01-2.25 2.25H5.25A2.25 2.25 0 013 15V5.25m18 0A2.25 2.25 0 0018.75 3H5.25A2.25 2.25 0 003 5.25m18 0V12a2.25 2.25 0 01-2.25 2.25H5.25A2.25 2.25 0 013 12V5.25" />
                      </svg>
                    </div>
                    <span className="text-[10px] font-black tracking-wider text-zinc-300 uppercase">
                      {islandActiveSignal ? islandActiveSignal.stock : "RELIANCE"} SETUP
                    </span>
                  </div>

                  {/* Waveform Equalizer */}
                  <div className="flex items-center gap-[2px] h-3 mr-1 shrink-0">
                    <span className="w-[1.5px] bg-emerald-400 rounded-full h-2.5 animate-wave-bar" style={{ animationDelay: "0.1s", animationDuration: "1s" }} />
                    <span className="w-[1.5px] bg-emerald-400 rounded-full h-3 animate-wave-bar" style={{ animationDelay: "0.3s", animationDuration: "1.4s" }} />
                    <span className="w-[1.5px] bg-emerald-400 rounded-full h-1.5 animate-wave-bar" style={{ animationDelay: "0.5s", animationDuration: "0.8s" }} />
                    <span className="w-[1.5px] bg-emerald-400 rounded-full h-2 animate-wave-bar" style={{ animationDelay: "0.2s", animationDuration: "1.1s" }} />
                  </div>
                </div>
              )}
            </div>

            <p className="text-[10px] text-muted-foreground mt-3 text-center">
              {islandExpanded ? "Click simulator island to collapse" : "Click simulator island to expand"}
            </p>
          </div>

          {/* LIVE SUBSCRIBER CHAT CARD */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-xl overflow-hidden flex flex-col md:flex-row h-[620px]">

            <div className={`w-full md:w-[320px] shrink-0 border-r border-slate-200 dark:border-slate-800 flex flex-col bg-slate-50/50 dark:bg-slate-900/50 min-h-0 ${activeProfileId ? "hidden md:flex" : "flex"}`}>
              {/* Sidebar Header */}
              <div className="p-4 flex items-center gap-3 border-b border-slate-200 dark:border-slate-800">
                <div className="h-10 w-10 rounded-xl bg-indigo-600 flex items-center justify-center text-white shrink-0 shadow-md">
                  <svg className="h-5.5 w-5.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
                  </svg>
                </div>
                <div className="text-left">
                  <h4 className="text-sm font-black text-slate-800 dark:text-slate-250">Tip Chat</h4>
                  <p className="text-[10px] text-slate-400 dark:text-slate-500 font-bold">Chat with your Sub Broker</p>
                </div>
              </div>

              {/* Search Bar */}
              <div className="p-3 border-b border-slate-200/50 dark:border-slate-850/60 relative flex items-center">
                <span className="absolute left-6 text-slate-400">
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                  </svg>
                </span>
                <input
                  type="text"
                  placeholder="Search chats..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full bg-slate-100 dark:bg-slate-800/80 border-0 rounded-xl py-2 px-3 pl-9 text-xs outline-none text-slate-800 dark:text-slate-200 placeholder-slate-400 focus:bg-white focus:ring-1 focus:ring-slate-300 dark:focus:ring-slate-700 transition-all font-semibold"
                />
              </div>

              {/* Chats List */}
              <div className="flex-1 overflow-y-auto p-2 space-y-1 scrollbar-thin scrollbar-thumb-slate-200 dark:scrollbar-thumb-slate-800">
                {filteredProfiles.map((profile) => {
                  const lastMsgInfo = getProfileLastMsg(profile.id);
                  const isActive = activeProfileId === profile.id;
                  return (
                    <div
                      key={profile.id}
                      onClick={() => setActiveProfileId(profile.id)}
                      className={`flex items-center gap-3 p-3 rounded-xl cursor-pointer transition-all duration-200 ${isActive
                        ? "bg-slate-100 dark:bg-slate-800 shadow-sm border border-slate-200/20 dark:border-slate-700/20"
                        : "hover:bg-slate-50 dark:hover:bg-slate-850/50"
                        }`}
                    >
                      {/* Avatar Circle with Online indicator */}
                      <div className="relative shrink-0">
                        {profile.img ? (
                          <img
                            src={profile.img}
                            alt={profile.name}
                            className="h-10 w-10 rounded-full object-cover border border-slate-200 dark:border-slate-700 shadow-sm"
                          />
                        ) : (
                          <div className={`h-10 w-10 rounded-full text-white text-xs font-black flex items-center justify-center ${profile.color}`}>
                            {profile.avatar}
                          </div>
                        )}
                        {profile.status === "Online" && (
                          <span className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full bg-emerald-500 border-2 border-white dark:border-slate-900" />
                        )}
                      </div>

                      {/* Chat details */}
                      <div className="flex-1 min-w-0 text-left">
                        <div className="flex justify-between items-baseline mb-0.5">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className="text-xs font-extrabold text-slate-800 dark:text-slate-250 truncate">{profile.name}</span>
                            {/* Role Badge */}
                            <span className={`text-[8px] font-black px-1.5 py-0.2 rounded-full tracking-wide uppercase shrink-0 ${profile.role === "Sub Broker"
                              ? "bg-indigo-550/10 text-indigo-650 dark:bg-indigo-950 dark:text-indigo-350"
                              : "bg-slate-200 dark:bg-slate-800 text-slate-650 dark:text-slate-400"
                              }`}>
                              {profile.role}
                            </span>
                          </div>
                          <span className="text-[9px] text-slate-450 dark:text-slate-500 font-mono font-bold shrink-0 ml-1">{lastMsgInfo.time}</span>
                        </div>
                        <p className="text-[10.5px] text-slate-500 dark:text-slate-400 truncate font-semibold">
                          {lastMsgInfo.message}
                        </p>
                      </div>
                    </div>
                  );
                })}
                {filteredProfiles.length === 0 && (
                  <div className="text-center text-xs text-slate-400 py-8 font-semibold">No chats found</div>
                )}
              </div>
            </div>

            {/* Right Column: Chat Thread Area */}
            <div className={`flex-1 flex flex-col bg-slate-50/20 dark:bg-slate-950/20 min-h-0 ${activeProfileId ? "flex" : "hidden md:flex"}`}>

              {/* Active Header */}
              {(() => {
                const activeProfile = CHAT_PROFILES.find(p => p.id === activeProfileId);
                if (!activeProfile) return null;
                return (
                  <div className="p-4 border-b border-slate-200 dark:border-slate-850 flex items-center justify-between bg-white dark:bg-slate-900 shrink-0 shadow-sm">
                    {/* Active Profile Info */}
                    <div className="flex items-center gap-3">
                      {/* Back Arrow icon */}
                      <button
                        onClick={() => setActiveProfileId("")}
                        className="p-1.5 text-slate-450 hover:text-slate-700 dark:hover:text-slate-250 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-full mr-1 cursor-pointer flex items-center justify-center border-0 md:hidden"
                      >
                        <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M10 19l-7-7m0 0l7-7m-7 7h18" />
                        </svg>
                      </button>
                      <div className="relative">
                        {activeProfile.img ? (
                          <img
                            src={activeProfile.img}
                            alt={activeProfile.name}
                            className="h-10 w-10 rounded-full object-cover border border-slate-200 dark:border-slate-700 shadow-sm"
                          />
                        ) : (
                          <div className={`h-10 w-10 rounded-full text-white text-xs font-black flex items-center justify-center ${activeProfile.color}`}>
                            {activeProfile.avatar}
                          </div>
                        )}
                        {activeProfile.status === "Online" && (
                          <span className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full bg-emerald-500 border-2 border-white dark:border-slate-900" />
                        )}
                      </div>
                      <div className="text-left">
                        <div className="flex items-center gap-1.5">
                          <span className="text-sm font-extrabold text-slate-800 dark:text-slate-100">{activeProfile.name}</span>
                          <span className={`text-[9px] font-black px-1.5 py-0.2 rounded-full tracking-wide uppercase ${activeProfile.role === "Sub Broker"
                            ? "bg-indigo-50 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300"
                            : "bg-slate-200 dark:bg-slate-800 text-slate-650 dark:text-slate-400"
                            }`}>
                            {activeProfile.role}
                          </span>
                        </div>
                        <div className="text-[10px] text-slate-500 dark:text-slate-400 flex items-center gap-1.5 mt-0.5 font-bold">
                          <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${activeProfile.status === "Online" ? "bg-emerald-500 animate-pulse" : "bg-slate-400"}`} />
                          {activeProfile.status === "Online" ? "Online" : "Offline"}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {/* Messages Box */}
              <div ref={chatContainerRef} className="flex-1 p-4 overflow-y-auto space-y-4 scrollbar-thin scrollbar-thumb-slate-200 dark:scrollbar-thumb-slate-850">
                {/* Date Divider */}
                <div className="flex justify-center my-3 relative">
                  <div className="absolute inset-0 flex items-center pointer-events-none">
                    <div className="w-full border-t border-slate-200/50 dark:border-slate-800/50" />
                  </div>
                  <span className="relative z-10 px-3 py-0.5 bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-450 text-[9px] font-black rounded-full uppercase tracking-wider shadow-sm border border-slate-200/40 dark:border-slate-700/40">
                    Today
                  </span>
                </div>

                {chatMessages
                  .filter(m => m.profileId === activeProfileId)
                  .map((msg) => {
                    const isSentByMe = msg.isSentByMe;
                    if (msg.isSystem) {
                      return (
                        <div key={msg.id} className="flex justify-center">
                          <div className="p-2.5 rounded-xl bg-blue-50/60 dark:bg-blue-950/20 border border-blue-200/30 text-blue-800 dark:text-blue-300 text-[10.5px] font-semibold flex items-center gap-2 max-w-[90%] shadow-sm">
                            <span>⚙️</span>
                            <span>{msg.message}</span>
                            <span className="text-[8px] font-mono text-slate-400">{msg.time}</span>
                          </div>
                        </div>
                      );
                    }

                    // Get Profile details for sender avatar
                    const senderProfile = CHAT_PROFILES.find(p => p.name === msg.sender || p.avatar === msg.avatar);
                    const senderImg = senderProfile?.img;

                    return (
                      <div
                        key={msg.id}
                        className={`flex gap-3 items-start max-w-[90%] ${isSentByMe ? "ml-auto flex-row-reverse" : "mr-auto"
                          }`}
                      >
                        {/* Avatar */}
                        <div className="shrink-0 relative">
                          {isSentByMe ? (
                            // Sent by me avatar (mocked as Rahul Mehta face if direct, or Owner)
                            <div className="relative">
                              <img
                                src="https://images.unsplash.com/photo-1500648767791-00dcc994a43e?auto=format&fit=crop&q=80&w=150&h=150"
                                alt="Me"
                                className="h-8 w-8 rounded-full object-cover border border-slate-200 dark:border-slate-700 shadow-sm"
                              />
                            </div>
                          ) : senderImg ? (
                            <img
                              src={senderImg}
                              alt={msg.sender}
                              className="h-8 w-8 rounded-full object-cover border border-slate-200 dark:border-slate-700 shadow-sm"
                            />
                          ) : (
                            <div className={`h-8 w-8 rounded-full text-white text-[10px] font-black flex items-center justify-center shadow-sm ${msg.color || "bg-indigo-650"}`}>
                              {msg.avatar}
                            </div>
                          )}
                        </div>

                        {/* Bubble */}
                        <div className={`flex flex-col ${isSentByMe ? "items-end" : "items-start"}`}>
                          {!isSentByMe && (
                            <span className="text-[10px] font-black text-slate-500 dark:text-slate-400 mb-0.5 ml-1">
                              {msg.sender}
                            </span>
                          )}

                          {msg.tip ? (
                            <div className="flex items-center gap-3">
                              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-slate-800 dark:text-slate-100 rounded-2xl shadow-md p-4 max-w-[340px] md:max-w-md font-sans text-left transition-all border-l-4 border-l-emerald-500">

                                <div className="flex items-center gap-1.5 text-rose-500 dark:text-rose-400 font-black text-[9px] tracking-wider uppercase">
                                  <svg className="h-3.5 w-3.5 text-rose-500 shrink-0" fill="currentColor" viewBox="0 0 20 20">
                                    <path fillRule="evenodd" d="M10 2a1 1 0 011 1v1.323l3.945 1.185a1 1 0 01.636 1.34l-2.223 5.556a1 1 0 01-.636.635L8 14.225V18a1 1 0 11-2 0v-4.17l-3.328-1.11a1 1 0 01-.636-.635l-2.223-5.556a1 1 0 01.636-1.34L6 4.323V3a1 1 0 011-1h3zm-2 4.417V9.75a1 1 0 102 0V6.417l-2-.6z" clipRule="evenodd" />
                                  </svg>
                                  NEW TIP
                                </div>

                                <div className="text-emerald-600 dark:text-emerald-400 font-extrabold text-base mt-1.5 tracking-tight">
                                  {msg.tip.action} {stocks[msg.tip.stock]?.name || msg.tip.stock}
                                </div>

                                {/* Live Details Row */}
                                {(() => {
                                  const liveStock = stocks[msg.tip.stock];
                                  const currentVal = liveStock ? liveStock.price : msg.tip.cmp;
                                  const currentChg = liveStock ? liveStock.change : msg.tip.change;
                                  const isUp = currentChg >= 0;
                                  return (
                                    <div className="flex items-center gap-1.5 mt-1.5 text-xs text-slate-700 dark:text-slate-300 font-semibold">
                                      <span>CMP: <span className="font-extrabold text-slate-900 dark:text-white">₹{currentVal.toFixed(2)}</span></span>
                                      <span className={`text-[8px] font-black px-1 py-0.2 rounded shrink-0 ${isUp ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-350' : 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-350'}`}>
                                        {liveStock ? "LIVE" : "STATIC"}
                                      </span>
                                      <span className={isUp ? "text-emerald-600 dark:text-emerald-400 font-extrabold" : "text-rose-600 dark:text-rose-400 font-extrabold"}>
                                        ({isUp ? "+" : ""}{currentChg.toFixed(2)}%)
                                      </span>
                                    </div>
                                  );
                                })()}

                                {/* Levels Spec */}
                                <div className="mt-3 space-y-1 text-xs text-slate-600 dark:text-slate-400 font-semibold">
                                  <div className="flex justify-between">
                                    <span>Target Price:</span>
                                    <span className="font-extrabold text-slate-900 dark:text-white">₹{msg.tip.target.toFixed(2)}</span>
                                  </div>
                                  <div className="flex justify-between">
                                    <span>Stop Loss:</span>
                                    <span className="font-extrabold text-slate-900 dark:text-white">₹{msg.tip.sl.toFixed(2)}</span>
                                  </div>
                                  <div className="flex justify-between">
                                    <span>Timeframe:</span>
                                    <span className="font-extrabold text-slate-800 dark:text-slate-200">{msg.tip.timeframe}</span>
                                  </div>
                                </div>

                                {/* Slider graphic */}
                                {(() => {
                                  const liveStock = stocks[msg.tip.stock];
                                  const currentVal = liveStock ? liveStock.price : msg.tip.cmp;
                                  const pct = getProgressPct(currentVal, msg.tip.sl, msg.tip.target);
                                  return (
                                    <div className="mt-4 mb-3 p-3 bg-slate-50 dark:bg-slate-950 rounded-xl border border-slate-100 dark:border-slate-850">
                                      <div className="flex justify-between text-[8px] font-black tracking-wider uppercase mb-1">
                                        <span className="text-rose-500">Loss Zone</span>
                                        <span className="text-emerald-500">Profit Zone</span>
                                      </div>

                                      <div className="w-full h-1 bg-slate-200 dark:bg-slate-850 rounded-full relative my-2">
                                        {/* Red bar */}
                                        <div
                                          className="absolute left-0 top-0 h-full bg-rose-500 rounded-l-full"
                                          style={{ width: `${pct}%` }}
                                        />
                                        {/* Green bar */}
                                        <div
                                          className="absolute right-0 top-0 h-full bg-emerald-500 rounded-r-full"
                                          style={{ width: `${100 - pct}%` }}
                                        />
                                        {/* Pin Handle */}
                                        <div
                                          className="absolute top-1/2 -translate-y-1/2 h-3.5 w-1 bg-slate-800 dark:bg-white rounded shadow-md"
                                          style={{ left: `${pct}%`, transform: "translate(-50%, -50%)" }}
                                        />
                                      </div>

                                      <div className="flex justify-between text-[8px] font-mono font-extrabold text-slate-450">
                                        <span>₹{msg.tip.sl.toFixed(2)}</span>
                                        <span className="text-emerald-600 dark:text-emerald-400 font-extrabold">CMP: ₹{currentVal.toFixed(2)}</span>
                                        <span>₹{msg.tip.target.toFixed(2)}</span>
                                      </div>
                                    </div>
                                  );
                                })()}

                                {/* Notes */}
                                <div className="text-[11px] leading-relaxed text-slate-650 dark:text-slate-400 font-semibold italic mb-3 border-l border-slate-200 dark:border-slate-850 pl-2">
                                  {msg.tip.notes}
                                </div>

                                {/* Footer Action counters */}
                                <div className="flex items-center justify-between border-t border-slate-100 dark:border-slate-800 pt-3">
                                  <div className="flex gap-2">
                                    <button
                                      onClick={() => handleReactionClick(msg.id, "like")}
                                      className="flex items-center gap-1 px-2 py-0.5 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 rounded-lg transition-colors cursor-pointer border-0 text-[10px] font-bold"
                                    >
                                      <span>👍</span>
                                      <span>{msg.tip.likes}</span>
                                    </button>
                                    <button
                                      onClick={() => handleReactionClick(msg.id, "heart")}
                                      className="flex items-center gap-1 px-2 py-0.5 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 rounded-lg transition-colors cursor-pointer border-0 text-[10px] font-bold"
                                    >
                                      <span>❤️</span>
                                      <span>{msg.tip.hearts}</span>
                                    </button>
                                  </div>
                                  <span className="font-mono font-bold text-[9px] text-slate-400">{msg.time}</span>
                                </div>

                              </div>

                              {/* Stock Chart Icon Button */}
                              <div className="flex items-center justify-center p-2 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800 hover:text-indigo-650 text-slate-400 cursor-pointer transition-all shadow-md shrink-0 w-12 h-12 active:scale-95 select-none" title="View Stock Chart">
                                <svg className="w-7 h-7" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
                                  <path d="M6 6v16h16" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                                  <path d="M10 15v3" stroke="currentColor" strokeWidth="4" strokeLinecap="round"/>
                                  <path d="M10 13v7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                                  <path d="M14 11v4" stroke="currentColor" strokeWidth="4" strokeLinecap="round"/>
                                  <path d="M14 9v8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                                  <path d="M18 8v5" stroke="currentColor" strokeWidth="4" strokeLinecap="round"/>
                                  <path d="M18 6v9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                                  <path d="M22 12v3" stroke="currentColor" strokeWidth="4" strokeLinecap="round"/>
                                  <path d="M22 10v7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                                </svg>
                              </div>
                            </div>
                          ) : (
                            // Standard Text bubble
                            <div
                              className={`rounded-2xl px-3.5 py-2.5 text-xs font-semibold leading-relaxed shadow-sm relative ${isSentByMe
                                ? "bg-indigo-650 text-white rounded-tr-none"
                                : "bg-white dark:bg-slate-900 border border-slate-150/40 dark:border-slate-800 text-slate-800 dark:text-slate-200 rounded-tl-none"
                                }`}
                            >
                              <p className="break-words text-left leading-normal">{msg.message}</p>

                              <div
                                className={`text-[8.5px] mt-1.5 font-semibold flex items-center justify-end gap-1 ${isSentByMe ? "text-indigo-200" : "text-slate-400"
                                  }`}
                              >
                                <span className="font-mono font-bold">{msg.time}</span>
                                {isSentByMe && (
                                  <span className="text-indigo-200 font-extrabold text-[10px]" title="Delivered">
                                    ✔✔
                                  </span>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                <div className="h-6 shrink-0 text-transparent select-none pointer-events-none" aria-hidden="true">&nbsp;</div>
                <div ref={chatEndRef} />
              </div>

            </div>
          </div>

        </div>
      </div>

      {/* Viewed Users List Details Modal (Overlay Backdrop) */}
      {viewedModalSignal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-fade-in">
          <div className="bg-card w-full max-w-lg rounded-2xl border border-border shadow-2xl p-6 relative animate-scale-up">

            {/* Close Button */}
            <button
              onClick={() => setViewedModalSignal(null)}
              className="absolute top-4 right-4 text-slate-400 hover:text-foreground transition-colors cursor-pointer"
            >
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>

            {/* Modal Title */}
            <div className="mb-4">
              <h4 className="text-base font-black text-foreground">
                Reader Views Log
              </h4>
              <p className="text-xs text-muted-foreground mt-0.5">
                Detailed audit trail for <span className="font-extrabold text-primary">{viewedModalSignal.stock}</span> trade signal
              </p>
            </div>

            {/* Setup info card in modal */}
            <div className="bg-slate-50 dark:bg-slate-800/20 border border-border rounded-xl p-3.5 mb-4 text-xs font-mono">
              <div className="flex justify-between mb-1.5">
                <span className="text-slate-400 font-semibold">Broadcaster Setup:</span>
                <span className="font-black text-slate-700 dark:text-slate-200">
                  Target ₹{viewedModalSignal.buyingValue.toFixed(2)}
                </span>
              </div>
              <div className="flex justify-between text-[10px]">
                <span className="text-rose-500 font-semibold">SL: ₹{viewedModalSignal.sl.toFixed(2)}</span>
                <span className="text-emerald-500 font-semibold">TP: ₹{viewedModalSignal.tp.toFixed(2)}</span>
              </div>
            </div>

            {/* List of Viewers */}
            <div className="max-h-[300px] overflow-y-auto space-y-3 pr-1 scrollbar-thin scrollbar-thumb-slate-200">
              {viewedModalSignal.views.length === 0 ? (
                <div className="py-8 text-center text-xs text-muted-foreground">
                  No views recorded. Click the <span className="font-semibold text-primary font-mono">👁️</span> icon on the table to simulate views.
                </div>
              ) : (
                viewedModalSignal.views.map((viewer, i) => (
                  <div key={i} className="flex items-start gap-3 p-2.5 rounded-xl border border-border/50 hover:bg-slate-50/50 dark:hover:bg-slate-800/10 transition-colors">
                    {/* Circle badge */}
                    <div className={`h-8 w-8 rounded-full text-white text-xs font-black flex items-center justify-center shrink-0 ${viewer.color}`}>
                      {viewer.avatar}
                    </div>
                    {/* Details */}
                    <div className="flex-1 min-w-0">
                      <div className="flex justify-between items-baseline">
                        <span className="text-xs font-extrabold text-foreground truncate">{viewer.name}</span>
                        <span className="text-[9px] text-muted-foreground font-mono font-bold">{viewer.timestamp}</span>
                      </div>
                      <div className="text-[10px] text-muted-foreground truncate">{viewer.email}</div>
                      <div className="text-[9px] text-slate-400 dark:text-slate-500 font-semibold flex items-center gap-1 mt-1">
                        <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
                        </svg>
                        {viewer.device}
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>

            {/* Modal footer Close */}
            <div className="mt-6 flex justify-end">
              <button
                onClick={() => setViewedModalSignal(null)}
                className="px-4 py-2 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-foreground text-xs font-bold rounded-xl transition-all cursor-pointer"
              >
                Close Logs
              </button>
            </div>

          </div>
        </div>
      )}

    </section>
  );
}
