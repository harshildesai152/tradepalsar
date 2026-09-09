"use client";

import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine, PieChart, Pie, Cell,
  BarChart, Bar, RadarChart, PolarGrid, PolarAngleAxis, Radar,
} from 'recharts';
import {
  Plus, X, Search, Trash2, Pencil, LayoutDashboard,
  BookOpen, StickyNote, Target, AlertTriangle, Loader2,
  ArrowUpRight, ArrowDownRight, Brain,
} from 'lucide-react';
import { Sidebar } from '@/components/ui/Sidebar';
import { Header } from '@/components/sectorscope/Header';
import { useTheme } from '@/lib/ThemeContext';
import { cn } from '@/lib/utils';
import { apiClient } from '@/lib/api';

// ── Constants ──────────────────────────────────────────────────────────────

const DEFAULT_SETUPS = ['Breakout', 'Trend following', 'Reversal', 'Scalping', 'Gap & go', 'Support / resistance', 'Momentum', 'Options selling', 'Options buying'];
const EMOTIONS = ['Calm', 'Confident', 'Neutral', 'Fear', 'Greed', 'FOMO', 'Angry', 'Revenge'];
const MISTAKES = ['Exited early', 'Moved stop-loss', 'Late entry', 'FOMO entry', 'Overtrading', 'Ignored plan', 'No stop-loss', 'Oversized position'];
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

// ── API layer ─────────────────────────────────────────────────────────────

const jApi = {
  // Trades
  getTrades: () => apiClient.get('/api/journal/trades').then(r => r.data?.data?.trades ?? r.data?.trades ?? []),
  createTrade: (p) => apiClient.post('/api/journal/trades', p).then(r => r.data?.data?.trade ?? r.data?.trade),
  updateTrade: (id, p) => apiClient.put(`/api/journal/trades/${id}`, p).then(r => r.data?.data?.trade ?? r.data?.trade),
  deleteTrade: (id) => apiClient.delete(`/api/journal/trades/${id}`),
  clearTrades: () => apiClient.delete('/api/journal/trades', { data: { confirm: true } }),

  // Screenshots
  uploadScreenshot: (tradeId, blob) => {
    const fd = new FormData();
    fd.append('file', blob, 'screenshot.jpg');
    return apiClient.post(`/api/journal/trades/${tradeId}/screenshots`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data?.data ?? r.data);
  },
  deleteScreenshot: (tradeId, screenshotId) =>
    apiClient.delete(`/api/journal/trades/${tradeId}/screenshots/${screenshotId}`),

  // Notes
  getNotes: () => apiClient.get('/api/journal/notes').then(r => r.data?.data?.notes ?? r.data?.notes ?? []),
  createNote: (p) => apiClient.post('/api/journal/notes', p).then(r => r.data?.data?.note ?? r.data?.note),
  updateNote: (id, p) => apiClient.put(`/api/journal/notes/${id}`, p).then(r => r.data?.data?.note ?? r.data?.note),
  deleteNote: (id) => apiClient.delete(`/api/journal/notes/${id}`),

  // Setups
  getSetups: () => apiClient.get('/api/journal/setups').then(r => r.data?.data?.setups ?? r.data?.setups ?? []),
  addSetup: (name) => apiClient.post('/api/journal/setups', { name }).then(r => r.data?.data?.setups ?? r.data?.setups ?? []),
  deleteSetup: (name) =>
    apiClient.delete(`/api/journal/setups/${encodeURIComponent(name)}`).then(r => r.data?.data?.setups ?? r.data?.setups ?? []),
};

// ── Helpers ─────────────────────────────────────────────────────────────────

function uid(p) { return (p || 'id') + '_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 7); }
function formatINR(n) { return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(n) || 0); }
function formatDate(iso) { if (!iso) return '—'; const dt = new Date(iso); if (isNaN(dt)) return '—'; return dt.toLocaleDateString('en-IN', { day: '2-digit', month: '2-digit', year: '2-digit' }); }
function formatHold(ms) { if (ms == null || ms < 0) return '—'; const min = Math.round(ms / 60000); if (min < 60) return `${min}m`; const hr = Math.round(min / 60); if (hr < 24) return `${hr}h`; return `${Math.round(hr / 24)}d`; }

// isPending = data: URL not yet on the server (new screenshot added in modal)
const isPending = (s) => typeof s === 'string' && s.startsWith('data:');
// extractId = last path segment without extension → screenshot ID in the backend
const extractScreenshotId = (url) => url.split('/').pop().split('.')[0];

function computeTrade(t) {
  const legs = t.legs || [];
  const openAction = t.direction === 'LONG' ? 'BUY' : 'SELL';
  const closeAction = t.direction === 'LONG' ? 'SELL' : 'BUY';
  const openLegs = legs.filter(l => l.action === openAction);
  const closeLegs = legs.filter(l => l.action === closeAction);
  const entryQty = openLegs.reduce((s, l) => s + (Number(l.qty) || 0), 0);
  const exitQty = closeLegs.reduce((s, l) => s + (Number(l.qty) || 0), 0);
  const entTot = openLegs.reduce((s, l) => s + (Number(l.qty) || 0) * (Number(l.price) || 0), 0);
  const extTot = closeLegs.reduce((s, l) => s + (Number(l.qty) || 0) * (Number(l.price) || 0), 0);
  const fees = legs.reduce((s, l) => s + (Number(l.fee) || 0), 0);
  const pos = entryQty - exitQty;
  const pnl = (t.direction === 'LONG' ? (extTot - entTot) : (entTot - extTot)) - fees;
  const returnPct = entTot ? (pnl / entTot) * 100 : 0;
  const times = legs.map(l => l.datetime).filter(Boolean).sort();
  const openTimes = openLegs.map(l => l.datetime).filter(Boolean).sort();
  const closeTimes = closeLegs.map(l => l.datetime).filter(Boolean).sort();
  let holdMs = null;
  if (openTimes.length) {
    const start = new Date(openTimes[0]);
    const end = pos === 0 && closeTimes.length ? new Date(closeTimes[closeTimes.length - 1]) : new Date();
    holdMs = end - start;
  }
  const status = pos !== 0 ? 'OPEN' : pnl > 0 ? 'WIN' : pnl < 0 ? 'LOSS' : 'FLAT';
  const lastDate = times.length ? times[times.length - 1] : null;
  const avgEntry = entryQty ? entTot / entryQty : 0;
  const stopLoss = t.stopLoss !== '' && t.stopLoss != null ? Number(t.stopLoss) : null;
  const riskPerUnit = stopLoss != null && avgEntry ? Math.abs(avgEntry - stopLoss) : null;
  const riskAmount = riskPerUnit != null ? riskPerUnit * entryQty : null;
  const rr = riskAmount && pos === 0 ? pnl / riskAmount : null;
  return { ...t, entryQty, exitQty, entTot, extTot, fees, pos, pnl, returnPct, holdMs, status, lastDate, avgEntry, avgExit: exitQty ? extTot / exitQty : 0, stopLoss, rr };
}

function compressImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = e => {
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, 560 / img.width);
        const canvas = document.createElement('canvas');
        canvas.width = img.width * scale; canvas.height = img.height * scale;
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        resolve(canvas.toDataURL('image/jpeg', 0.72));
      };
      img.onerror = reject; img.src = e.target.result;
    };
    reader.onerror = reject; reader.readAsDataURL(file);
  });
}

const emptyLeg = () => ({ id: uid('leg'), action: 'BUY', datetime: '', qty: '', price: '', fee: '' });
const emptyTrade = () => ({
  id: null, market: 'STOCK', symbol: '', direction: 'LONG',
  target: '', stopLoss: '', legs: [emptyLeg()], tags: [], emotion: '',
  mistakes: [], notes: '', confidence: 5, screenshots: [],
  _deletedScreenshots: [], // IDs of server-uploaded screenshots removed in this session
});

// ── Status helpers ───────────────────────────────────────────────────────────

const STATUS_CLS = {
  WIN:  'text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border border-emerald-500/20',
  LOSS: 'text-rose-600 dark:text-rose-500 bg-rose-500/10 border border-rose-500/20',
  OPEN: 'text-amber-600 dark:text-amber-400 bg-amber-500/10 border border-amber-500/20',
  FLAT: 'text-muted-foreground bg-secondary border border-border',
};
const PNL_CLS = (v) => v >= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-500';
const PIE_COLORS = { Win: '#10b981', Loss: '#f43f5e', Breakeven: '#6b7280' };

// ── Shared UI atoms ──────────────────────────────────────────────────────────

const inputCls = 'w-full bg-input border border-border rounded-xl px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring transition-colors';
const labelCls = 'block text-[10px] font-bold uppercase tracking-wider text-muted-foreground mb-1.5';
const btnPrimary = 'inline-flex items-center gap-1.5 bg-primary text-primary-foreground px-4 py-2 rounded-xl text-xs font-bold hover:opacity-90 transition-opacity cursor-pointer border-0 disabled:opacity-50 disabled:cursor-not-allowed';
const btnGhost = 'inline-flex items-center gap-1.5 bg-secondary text-foreground px-3 py-2 rounded-xl text-xs font-bold hover:bg-secondary/60 transition-colors cursor-pointer border border-border';
const btnDanger = 'inline-flex items-center gap-1.5 text-destructive bg-destructive/5 border border-destructive/25 px-4 py-2 rounded-xl text-xs font-bold hover:bg-destructive/10 cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-not-allowed';

function Pill({ children, className }) {
  return <span className={cn('inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold', className)}>{children}</span>;
}

function StatCard({ label, value, valueClass, sub }) {
  return (
    <div className="bg-card border border-border rounded-xl p-4 shadow-sm">
      <div className={labelCls} style={{ margin: 0, marginBottom: 6 }}>{label}</div>
      <div className={cn('font-mono text-lg font-bold text-foreground', valueClass)}>{value}</div>
      {sub && <div className="text-[10px] text-muted-foreground font-semibold mt-1">{sub}</div>}
    </div>
  );
}

// ── Error toast ──────────────────────────────────────────────────────────────

function ErrorToast({ message, onDismiss }) {
  if (!message) return null;
  return (
    <div className="fixed bottom-6 right-6 z-[70] flex items-center gap-3 bg-destructive/10 border border-destructive/30 text-destructive rounded-xl px-4 py-3 shadow-lg max-w-xs">
      <AlertTriangle size={14} className="shrink-0" />
      <span className="text-xs font-semibold flex-1">{message}</span>
      <button onClick={onDismiss} className="cursor-pointer hover:opacity-70 shrink-0"><X size={13} /></button>
    </div>
  );
}

// ── Main component ───────────────────────────────────────────────────────────

export default function JournalDashboard() {
  const { theme } = useTheme();
  const isDark = theme === 'dark';

  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeSidebarTab, setActiveSidebarTab] = useState('Journal');
  const [tab, setTab] = useState('overview');

  const [trades, setTrades] = useState([]);
  const [notes, setNotes] = useState([]);
  const [setups, setSetups] = useState(DEFAULT_SETUPS);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [apiError, setApiError] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);

  const [tradeModal, setTradeModal] = useState(null);
  const [tradeSubTab, setTradeSubTab] = useState('General');
  const [tagInput, setTagInput] = useState('');
  const [noteModal, setNoteModal] = useState(null);
  const [setupPrompt, setSetupPrompt] = useState(false);
  const [newSetupName, setNewSetupName] = useState('');
  const [lightbox, setLightbox] = useState(null);
  const fileInputRef = useRef(null);

  const [search, setSearch] = useState('');
  const [filterMarket, setFilterMarket] = useState('All');
  const [filterStatus, setFilterStatus] = useState('All');

  const chartStyle = useMemo(() => ({
    grid: isDark ? 'rgba(255,255,255,0.07)' : '#e5e7eb',
    axis: isDark ? '#6b7280' : '#9ca3af',
    tooltip: {
      contentStyle: {
        background: isDark ? 'oklch(0.23 0.035 262)' : '#fff',
        border: `1px solid ${isDark ? 'rgba(255,255,255,0.1)' : '#e5e7eb'}`,
        borderRadius: 10, fontSize: 11,
        color: isDark ? '#f3f4f6' : '#111827',
        fontFamily: 'ui-monospace, monospace',
      }
    }
  }), [isDark]);

  // ── Initial load (parallel) ───────────────────────────────────────────────

  useEffect(() => {
    async function load() {
      try {
        const [t, n, s] = await Promise.all([jApi.getTrades(), jApi.getNotes(), jApi.getSetups()]);
        setTrades(t);
        setNotes(n);
        setSetups(s.length ? s : DEFAULT_SETUPS);
      } catch (err) {
        setApiError(err.message || 'Failed to load journal');
      } finally {
        setLoaded(true);
      }
    }
    load();
  }, []);

  const enriched = useMemo(() => trades.map(computeTrade), [trades]);
  const closed = useMemo(() => enriched.filter(t => t.pos === 0 && t.entTot > 0), [enriched]);

  const stats = useMemo(() => {
    const total = closed.length;
    const wins = closed.filter(t => t.pnl > 0);
    const losses = closed.filter(t => t.pnl < 0);
    const flat = closed.filter(t => t.pnl === 0);
    const netPnl = closed.reduce((s, t) => s + t.pnl, 0);
    const winRate = total ? (wins.length / total) * 100 : 0;
    const gp = wins.reduce((s, t) => s + t.pnl, 0);
    const gl = Math.abs(losses.reduce((s, t) => s + t.pnl, 0));
    const profitFactor = gl ? gp / gl : gp ? Infinity : 0;
    const expectancy = total ? netPnl / total : 0;
    const rrTrades = closed.filter(t => t.rr != null);
    const avgRR = rrTrades.length ? rrTrades.reduce((s, t) => s + t.rr, 0) / rrTrades.length : null;
    const sorted = closed.slice().sort((a, b) => (a.lastDate || '').localeCompare(b.lastDate || ''));
    const curve = [];
    sorted.reduce((cum, t, i) => {
      const equity = cum + t.pnl;
      curve.push({ i: i + 1, date: formatDate(t.lastDate), equity: Math.round(equity) });
      return equity;
    }, 0);
    let bestStreak = 0, run = 0, runType = null;
    for (const t of sorted) { const w = t.pnl > 0; if (runType === w) run++; else { run = 1; runType = w; } if (w && run > bestStreak) bestStreak = run; }
    const openCount = enriched.filter(t => t.pos !== 0).length;
    const dailyMap = {};
    sorted.forEach(t => { const d = formatDate(t.lastDate); dailyMap[d] = (dailyMap[d] || 0) + t.pnl; });
    const daily = Object.entries(dailyMap).map(([date, pnl]) => ({ date, pnl: Math.round(pnl) }));
    const rrBuckets = [{ label: '≤0', min: -Infinity, max: 0 }, { label: '0–1', min: 0, max: 1 }, { label: '1–2', min: 1, max: 2 }, { label: '2–3', min: 2, max: 3 }, { label: '3–4', min: 3, max: 4 }, { label: '4+', min: 4, max: Infinity }];
    const rrDist = rrBuckets.map(b => ({ label: b.label, count: rrTrades.filter(t => t.rr > b.min && t.rr <= b.max).length }));
    const dayStats = DAYS.map(d => ({ day: d, win: 0, total: 0 }));
    closed.forEach(t => { if (!t.lastDate) return; const dow = new Date(t.lastDate).getDay(); dayStats[dow].total++; if (t.pnl > 0) dayStats[dow].win++; });
    const winByDay = dayStats.map(d => ({ day: d.day, rate: d.total ? Math.round((d.win / d.total) * 100) : 0, total: d.total }));
    const strategyMap = {};
    closed.forEach(t => {
      (t.tags?.length ? t.tags : ['Untagged']).forEach(tag => {
        if (!strategyMap[tag]) strategyMap[tag] = { name: tag, trades: 0, wins: 0, profit: 0, rrSum: 0, rrCount: 0 };
        strategyMap[tag].trades++; if (t.pnl > 0) strategyMap[tag].wins++; strategyMap[tag].profit += t.pnl;
        if (t.rr != null) { strategyMap[tag].rrSum += t.rr; strategyMap[tag].rrCount++; }
      });
    });
    const strategyPerf = Object.values(strategyMap).map(s => ({ ...s, winRate: s.trades ? (s.wins / s.trades) * 100 : 0, avgRR: s.rrCount ? s.rrSum / s.rrCount : null })).sort((a, b) => b.profit - a.profit);
    const emotionMap = {};
    closed.forEach(t => { if (!t.emotion) return; if (!emotionMap[t.emotion]) emotionMap[t.emotion] = { name: t.emotion, trades: 0, wins: 0 }; emotionMap[t.emotion].trades++; if (t.pnl > 0) emotionMap[t.emotion].wins++; });
    const emotionPerf = Object.values(emotionMap).map(e => ({ ...e, winRate: e.trades ? Math.round((e.wins / e.trades) * 100) : 0 })).sort((a, b) => b.trades - a.trades);
    const mistakeMap = {}; MISTAKES.forEach(m => { mistakeMap[m] = 0; });
    closed.forEach(t => (t.mistakes || []).forEach(m => { mistakeMap[m] = (mistakeMap[m] || 0) + 1; }));
    const mistakeFreq = Object.entries(mistakeMap).map(([name, count]) => ({ name, count })).filter(m => m.count > 0).sort((a, b) => b.count - a.count);
    const withMistakes = closed.filter(t => (t.mistakes || []).length > 0).length;
    const disciplineScore = total ? Math.round(((total - withMistakes) / total) * 100) : 100;
    const todayStr = new Date().toDateString();
    const todayTrades = closed.filter(t => t.lastDate && new Date(t.lastDate).toDateString() === todayStr);
    const todayPnl = todayTrades.reduce((s, t) => s + t.pnl, 0);
    const consistency = closed.length > 1 ? (() => { const mean = netPnl / total; const v = closed.reduce((s, t) => s + Math.pow(t.pnl - mean, 2), 0) / total; const sd = Math.sqrt(v); return Math.max(0, Math.min(100, Math.round(100 - Math.abs(mean !== 0 ? sd / mean : 1) * 20))); })() : 50;
    const rrScore = avgRR != null ? Math.max(0, Math.min(100, Math.round(avgRR * 33))) : 50;
    const scorecard = [{ axis: 'Win rate', value: Math.round(winRate) }, { axis: 'Risk:Reward', value: rrScore }, { axis: 'Discipline', value: disciplineScore }, { axis: 'Consistency', value: consistency }];
    const bestDay = winByDay.filter(d => d.total > 0).sort((a, b) => b.rate - a.rate)[0];
    const bestStrategy = strategyPerf.filter(s => s.trades >= 2)[0];
    return { total, wins: wins.length, losses: losses.length, flat: flat.length, netPnl, winRate, profitFactor, expectancy, avgRR, curve, bestStreak, openCount, daily, rrDist, winByDay, strategyPerf, emotionPerf, mistakeFreq, disciplineScore, todayTrades, todayPnl, todayWins: todayTrades.filter(t => t.pnl > 0).length, scorecard, bestDay, bestStrategy };
  }, [closed, enriched]);

  const filtered = useMemo(() => enriched.slice()
    .sort((a, b) => (b.lastDate || '').localeCompare(a.lastDate || ''))
    .filter(t => {
      if (search && !t.symbol.toLowerCase().includes(search.toLowerCase())) return false;
      if (filterMarket !== 'All' && t.market !== filterMarket) return false;
      if (filterStatus !== 'All' && t.status !== filterStatus) return false;
      return true;
    }), [enriched, search, filterMarket, filterStatus]);

  // ── Trade handlers ────────────────────────────────────────────────────────

  function openNewTrade() { setTradeModal(emptyTrade()); setTradeSubTab('General'); }
  function openEditTrade(t) {
    setTradeModal({
      ...t,
      target: t.target ?? '',
      stopLoss: t.stopLoss ?? '',
      emotion: t.emotion || '',
      mistakes: t.mistakes || [],
      _deletedScreenshots: [],
    });
    setTradeSubTab('General');
  }
  function closeTradeModal() { setTradeModal(null); setTagInput(''); }

  async function saveTrade() {
    if (!tradeModal.symbol || !tradeModal.legs.some(l => l.qty && l.price)) return;
    setSaving(true);
    try {
      const cleanLegs = tradeModal.legs
        .filter(l => l.qty && l.price)
        .map(l => ({
          id: l.id,
          action: l.action,
          datetime: l.datetime || null,
          qty: Number(l.qty),
          price: Number(l.price),
          fee: l.fee !== '' ? Number(l.fee) : 0,
        }));
      const pendingScreenshots = tradeModal.screenshots.filter(isPending);
      const uploadedScreenshots = tradeModal.screenshots.filter(s => !isPending(s));

      const payload = {
        market: tradeModal.market,
        symbol: tradeModal.symbol,
        direction: tradeModal.direction,
        target: tradeModal.target !== '' ? Number(tradeModal.target) : null,
        stopLoss: tradeModal.stopLoss !== '' ? Number(tradeModal.stopLoss) : null,
        legs: cleanLegs,
        tags: tradeModal.tags,
        emotion: tradeModal.emotion,
        confidence: tradeModal.confidence,
        mistakes: tradeModal.mistakes,
        notes: tradeModal.notes,
        screenshots: uploadedScreenshots,
      };

      // 1. Delete screenshots the user removed (if editing an existing trade)
      if (tradeModal.id && tradeModal._deletedScreenshots?.length) {
        await Promise.allSettled(
          tradeModal._deletedScreenshots.map(scId => jApi.deleteScreenshot(tradeModal.id, scId))
        );
      }

      // 2. Create or update the trade
      let saved;
      if (!tradeModal.id) {
        saved = await jApi.createTrade(payload);
        setTrades(prev => [...prev, saved]);
      } else {
        saved = await jApi.updateTrade(tradeModal.id, payload);
        setTrades(prev => prev.map(t => t.id === saved.id ? saved : t));
      }

      // 3. Upload pending screenshots (base64 → multipart)
      if (pendingScreenshots.length > 0) {
        const newUrls = [];
        for (const b64 of pendingScreenshots) {
          try {
            const blob = await fetch(b64).then(r => r.blob());
            const result = await jApi.uploadScreenshot(saved.id, blob);
            if (result?.url) newUrls.push(result.url);
          } catch { /* skip failed screenshot, don't block save */ }
        }
        if (newUrls.length > 0) {
          const updated = await jApi.updateTrade(saved.id, {
            ...payload,
            screenshots: [...uploadedScreenshots, ...newUrls],
          });
          setTrades(prev => prev.map(t => t.id === updated.id ? updated : t));
        }
      }

      closeTradeModal();
    } catch (err) {
      setApiError(err.message || 'Failed to save trade');
    } finally {
      setSaving(false);
    }
  }

  async function deleteTrade(id) {
    setSaving(true);
    try {
      await jApi.deleteTrade(id);
      setTrades(prev => prev.filter(t => t.id !== id));
      closeTradeModal();
    } catch (err) {
      setApiError(err.message || 'Failed to delete trade');
    } finally {
      setSaving(false);
    }
  }

  async function clearAllTrades() {
    try {
      await jApi.clearTrades();
      setTrades([]);
      setConfirmClear(false);
    } catch (err) {
      setApiError(err.message || 'Failed to clear trades');
    }
  }

  // ── Leg / tag / mistake helpers ───────────────────────────────────────────

  function updateLeg(idx, key, val) { setTradeModal(m => ({ ...m, legs: m.legs.map((l, i) => i === idx ? { ...l, [key]: val } : l) })); }
  function addLeg() {
    setTradeModal(m => {
      const lastLeg = m.legs[m.legs.length - 1];
      const nextAction = lastLeg && lastLeg.action === 'BUY' ? 'SELL' : 'BUY';
      const newLeg = { ...emptyLeg(), action: nextAction };
      return {
        ...m,
        legs: [...m.legs, newLeg]
      };
    });
  }
  function removeLeg(idx) { setTradeModal(m => ({ ...m, legs: m.legs.filter((_, i) => i !== idx) })); }
  function addTag(tag) { const c = tag.trim(); if (!c) return; setTradeModal(m => m.tags.includes(c) ? m : ({ ...m, tags: [...m.tags, c] })); setTagInput(''); }
  function removeTag(tag) { setTradeModal(m => ({ ...m, tags: m.tags.filter(t => t !== tag) })); }
  function toggleMistake(mk) { setTradeModal(m => ({ ...m, mistakes: m.mistakes.includes(mk) ? m.mistakes.filter(x => x !== mk) : [...m.mistakes, mk] })); }

  // ── Screenshot handlers ───────────────────────────────────────────────────

  async function handleFiles(e) {
    for (const file of Array.from(e.target.files || [])) {
      try {
        const dataUrl = await compressImage(file);
        setTradeModal(m => ({ ...m, screenshots: [...m.screenshots, dataUrl] }));
      } catch {}
    }
    e.target.value = '';
  }

  function removeScreenshot(idx) {
    const s = tradeModal.screenshots[idx];
    const updated = { ...tradeModal, screenshots: tradeModal.screenshots.filter((_, i) => i !== idx) };
    // Track uploaded URLs for server-side deletion on save
    if (tradeModal.id && !isPending(s)) {
      updated._deletedScreenshots = [...(tradeModal._deletedScreenshots || []), extractScreenshotId(s)];
    }
    setTradeModal(updated);
  }

  // ── Setup handlers ────────────────────────────────────────────────────────

  async function saveNewSetup() {
    const c = newSetupName.trim();
    if (!c || setups.includes(c)) return;
    try {
      const updated = await jApi.addSetup(c);
      setSetups(updated.length ? updated : [...setups, c]);
      setNewSetupName('');
      setSetupPrompt(false);
    } catch (err) {
      setApiError(err.message || 'Failed to add setup');
    }
  }

  // ── Note handlers ─────────────────────────────────────────────────────────

  async function saveNote() {
    if (!noteModal.text.trim()) return;
    setSaving(true);
    try {
      const payload = { title: noteModal.title, text: noteModal.text };
      if (noteModal.id) {
        const updated = await jApi.updateNote(noteModal.id, payload);
        setNotes(prev => prev.map(n => n.id === updated.id ? updated : n));
      } else {
        const created = await jApi.createNote(payload);
        setNotes(prev => [created, ...prev]);
      }
      setNoteModal(null);
    } catch (err) {
      setApiError(err.message || 'Failed to save note');
    } finally {
      setSaving(false);
    }
  }

  async function deleteNote(id) {
    try {
      await jApi.deleteNote(id);
      setNotes(prev => prev.filter(n => n.id !== id));
    } catch (err) {
      setApiError(err.message || 'Failed to delete note');
    }
  }

  // ── Render ────────────────────────────────────────────────────────────────

  const tabs = [
    { id: 'overview', label: 'Overview', Icon: LayoutDashboard },
    { id: 'journal', label: 'Trade history', Icon: BookOpen },
    { id: 'notes', label: 'Notes', Icon: StickyNote },
  ];

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <Sidebar currentPage="journal" activeSidebarTab={activeSidebarTab} setActiveSidebarTab={setActiveSidebarTab} isCollapsed={isCollapsed} setIsCollapsed={setIsCollapsed} />

      <main className="flex-1 flex flex-col overflow-hidden">
        <Header title="Trade Journal" subtitle="Track · Analyze · Improve" isCollapsed={isCollapsed} setIsCollapsed={setIsCollapsed} showTimeframe={false} showNotifications={false} indicatorText="J" />

        <div className="flex-1 overflow-auto">
          {/* Tab bar */}
          <div className="sticky top-0 z-10 bg-background/95 backdrop-blur-sm border-b border-border px-6 flex items-center justify-between">
            <div className="flex">
              {tabs.map(({ id, label, Icon }) => (
                <button key={id} onClick={() => setTab(id)}
                  className={cn('flex items-center gap-2 px-4 py-3.5 text-xs font-bold border-b-2 transition-colors cursor-pointer',
                    tab === id ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
                  )}>
                  <Icon size={13} /> {label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2 py-2">
              <button className={btnGhost} onClick={() => setSetupPrompt(true)}><Target size={12} /> Setup</button>
              <button className={btnPrimary} onClick={openNewTrade}><Plus size={12} /> New trade</button>
            </div>
          </div>

          {/* Content */}
          <div className="p-6">
            {!loaded ? (
              <div className="flex items-center justify-center gap-3 py-20 text-muted-foreground text-sm font-semibold">
                <Loader2 size={16} className="animate-spin" /> Opening your ledger…
              </div>
            ) : trades.length === 0 && tab !== 'notes' ? (
              <EmptyState onAdd={openNewTrade} />
            ) : tab === 'overview' ? (
              <Overview stats={stats} enriched={enriched} chartStyle={chartStyle} onViewAll={() => setTab('journal')} onEdit={openEditTrade} />
            ) : tab === 'journal' ? (
              <JournalView filtered={filtered} search={search} setSearch={setSearch} filterMarket={filterMarket} setFilterMarket={setFilterMarket} filterStatus={filterStatus} setFilterStatus={setFilterStatus} onEdit={openEditTrade} hasAny={trades.length > 0} onAdd={openNewTrade} />
            ) : (
              <Notes notes={notes} onEdit={n => setNoteModal(n)} onDelete={deleteNote} onAdd={() => setNoteModal({ id: null, title: '', text: '' })} />
            )}

            {loaded && trades.length > 0 && (
              <div className="mt-8 pt-5 border-t border-border flex justify-end">
                {!confirmClear ? (
                  <button className="text-[11px] text-muted-foreground hover:text-destructive font-bold transition-colors cursor-pointer" onClick={() => setConfirmClear(true)}>Clear all trades</button>
                ) : (
                  <span className="flex items-center gap-3 text-[11px] text-muted-foreground">
                    Delete all {trades.length} trades? This can&apos;t be undone.
                    <button className={btnDanger} style={{ padding: '4px 10px', fontSize: 11 }} onClick={clearAllTrades}>Yes, clear</button>
                    <button className={btnGhost} style={{ padding: '4px 10px', fontSize: 11 }} onClick={() => setConfirmClear(false)}>Cancel</button>
                  </span>
                )}
              </div>
            )}
          </div>
        </div>
      </main>

      {/* ── Trade modal ─────────────────────────────────────────────────── */}
      {tradeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4" onClick={closeTradeModal}>
          <div className="bg-card border border-border rounded-2xl w-full max-w-2xl max-h-[90vh] overflow-auto shadow-2xl" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <h3 className="font-display font-black text-sm text-foreground tracking-tight">Trade entry</h3>
              <button onClick={closeTradeModal} className="text-muted-foreground hover:text-foreground transition-colors cursor-pointer"><X size={16} /></button>
            </div>

            {/* Sub-tabs */}
            <div className="flex border-b border-border px-5">
              {['General', 'Journal'].map(st => (
                <button key={st} onClick={() => setTradeSubTab(st)}
                  className={cn('px-4 py-3 text-xs font-bold border-b-2 transition-colors cursor-pointer',
                    tradeSubTab === st ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
                  )}>{st}</button>
              ))}
            </div>

            <div className="p-5">
              {tradeSubTab === 'General' ? (
                <div>
                  <div className="grid grid-cols-2 sm:grid-cols-[1fr_2fr_1fr_1fr_auto] gap-3 mb-5 items-end">
                    <div>
                      <label className={labelCls}>Market</label>
                      <select className={inputCls} value={tradeModal.market} onChange={e => setTradeModal(m => ({ ...m, market: e.target.value }))}>
                        <option>STOCK</option><option>OPTION</option><option>FUTURES</option>
                      </select>
                    </div>
                    <div>
                      <label className={labelCls}>Symbol</label>
                      <input className={inputCls} placeholder="e.g. TATAELXSI 5800 CE" value={tradeModal.symbol} onChange={e => setTradeModal(m => ({ ...m, symbol: e.target.value.toUpperCase() }))} />
                    </div>
                    <div>
                      <label className={labelCls}>Target</label>
                      <input className={inputCls} type="number" value={tradeModal.target} onChange={e => setTradeModal(m => ({ ...m, target: e.target.value }))} />
                    </div>
                    <div>
                      <label className={labelCls}>Stop-loss</label>
                      <input className={inputCls} type="number" value={tradeModal.stopLoss} onChange={e => setTradeModal(m => ({ ...m, stopLoss: e.target.value }))} />
                    </div>
                    <div>
                      <button onClick={() => setTradeModal(m => ({ ...m, direction: m.direction === 'LONG' ? 'SHORT' : 'LONG' }))}
                        className={cn('px-4 py-2 rounded-xl text-xs font-bold border cursor-pointer transition-colors',
                          tradeModal.direction === 'LONG'
                            ? 'text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border-emerald-500/25'
                            : 'text-rose-600 dark:text-rose-500 bg-rose-500/10 border-rose-500/25'
                        )}>{tradeModal.direction}</button>
                    </div>
                  </div>

                  <div className="overflow-x-auto rounded-xl border border-border mb-4">
                    <table className="w-full text-xs">
                      <thead className="border-b border-border bg-secondary/40">
                        <tr>{['', 'Action', 'Date / time', 'Quantity', 'Price', 'Fee'].map(h => (
                          <th key={h} className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-wider text-muted-foreground whitespace-nowrap">{h}</th>
                        ))}</tr>
                      </thead>
                      <tbody>
                        {tradeModal.legs.map((leg, idx) => (
                          <tr key={leg.id} className="border-b border-border last:border-0">
                            <td className="px-2 py-2">
                              <button onClick={() => removeLeg(idx)} className="text-muted-foreground hover:text-destructive cursor-pointer transition-colors"><X size={13} /></button>
                            </td>
                            <td className="px-2 py-2">
                              <button onClick={() => updateLeg(idx, 'action', leg.action === 'BUY' ? 'SELL' : 'BUY')}
                                className={cn('px-3 py-1 rounded-lg text-[10px] font-bold cursor-pointer transition-colors border',
                                  leg.action === 'BUY' ? 'text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border-emerald-500/20' : 'text-rose-600 dark:text-rose-500 bg-rose-500/10 border-rose-500/20'
                                )}>{leg.action}</button>
                            </td>
                            <td className="px-2 py-2"><input className={cn(inputCls, 'w-44 text-xs py-1.5')} type="datetime-local" value={leg.datetime} onChange={e => updateLeg(idx, 'datetime', e.target.value)} /></td>
                            <td className="px-2 py-2"><input className={cn(inputCls, 'w-20 text-xs py-1.5')} type="number" value={leg.qty} onChange={e => updateLeg(idx, 'qty', e.target.value)} /></td>
                            <td className="px-2 py-2"><input className={cn(inputCls, 'w-24 text-xs py-1.5')} type="number" step="0.01" value={leg.price} onChange={e => updateLeg(idx, 'price', e.target.value)} /></td>
                            <td className="px-2 py-2"><input className={cn(inputCls, 'w-20 text-xs py-1.5')} type="number" step="0.01" value={leg.fee} onChange={e => updateLeg(idx, 'fee', e.target.value)} /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="flex justify-center">
                    <button className={btnGhost} onClick={addLeg}><Plus size={12} /> Add leg</button>
                  </div>
                </div>
              ) : (
                <div className="space-y-5">
                  <div>
                    <label className={labelCls}>Tags / strategy</label>
                    <div className="flex flex-wrap gap-2 p-3 bg-secondary/40 rounded-xl border border-border min-h-[42px] mb-2">
                      {tradeModal.tags.map(tag => (
                        <Pill key={tag} className="bg-primary/10 text-primary border border-primary/20">
                          {tag}<button onClick={() => removeTag(tag)} className="cursor-pointer hover:opacity-60"><X size={9} /></button>
                        </Pill>
                      ))}
                      <input className="bg-transparent border-none outline-none text-xs text-foreground flex-1 min-w-24 placeholder:text-muted-foreground" placeholder="Type and press enter" value={tagInput} onChange={e => setTagInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addTag(tagInput); } }} />
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {setups.filter(s => !tradeModal.tags.includes(s)).map(s => (
                        <button key={s} onClick={() => addTag(s)} className="text-[10px] text-muted-foreground border border-dashed border-border rounded-full px-3 py-0.5 hover:border-primary hover:text-primary cursor-pointer transition-colors">+ {s}</button>
                      ))}
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <label className={labelCls}>Emotion</label>
                      <select className={inputCls} value={tradeModal.emotion} onChange={e => setTradeModal(m => ({ ...m, emotion: e.target.value }))}>
                        <option value="">Not set</option>
                        {EMOTIONS.map(em => <option key={em}>{em}</option>)}
                      </select>
                    </div>
                    <div>
                      <label className={labelCls}>Confidence: <span className="text-primary">{tradeModal.confidence}/10</span></label>
                      <input type="range" min="0" max="10" value={tradeModal.confidence} onChange={e => setTradeModal(m => ({ ...m, confidence: Number(e.target.value) }))} className="w-full accent-primary" />
                      <div className="flex justify-between text-[9px] text-muted-foreground mt-0.5"><span>0</span><span>5</span><span>10</span></div>
                    </div>
                  </div>

                  <div>
                    <label className={labelCls}>Mistakes (if any)</label>
                    <div className="flex flex-wrap gap-2">
                      {MISTAKES.map(mk => (
                        <button key={mk} onClick={() => toggleMistake(mk)}
                          className={cn('px-3 py-1 rounded-full text-[10px] font-bold cursor-pointer transition-colors border',
                            tradeModal.mistakes.includes(mk)
                              ? 'text-rose-600 dark:text-rose-400 bg-rose-500/10 border-rose-500/25'
                              : 'text-muted-foreground bg-secondary border-border hover:border-primary/40'
                          )}>{mk}</button>
                      ))}
                    </div>
                  </div>

                  <div>
                    <label className={labelCls}>Notes</label>
                    <textarea className={cn(inputCls, 'resize-none')} rows={3} placeholder="What worked, what didn't, chart context…" value={tradeModal.notes} onChange={e => setTradeModal(m => ({ ...m, notes: e.target.value }))} />
                  </div>

                  <div>
                    <label className={labelCls}>Screenshots</label>
                    <div className="flex flex-wrap gap-3">
                      <button onClick={() => fileInputRef.current?.click()} className="w-16 h-16 rounded-xl border-2 border-dashed border-border flex items-center justify-center text-muted-foreground hover:border-primary/50 hover:text-primary transition-colors cursor-pointer">
                        <Plus size={18} />
                      </button>
                      <input ref={fileInputRef} type="file" accept="image/*" multiple className="hidden" onChange={handleFiles} />
                      {tradeModal.screenshots.map((s, idx) => (
                        <div key={idx} className="relative w-16 h-16">
                          <img src={s} alt="" className="w-16 h-16 object-cover rounded-xl border border-border cursor-zoom-in" onClick={() => setLightbox(s)} />
                          <button onClick={() => removeScreenshot(idx)} className="absolute -top-1.5 -right-1.5 w-4 h-4 bg-destructive text-white rounded-full flex items-center justify-center cursor-pointer"><X size={9} /></button>
                          {isPending(s) && (
                            <span className="absolute bottom-0.5 left-0.5 text-[8px] bg-amber-500/80 text-white rounded px-1 font-bold">new</span>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>

            <div className="flex items-center justify-between px-5 py-4 border-t border-border bg-secondary/20">
              {tradeModal.id
                ? <button className={btnDanger} onClick={() => deleteTrade(tradeModal.id)} disabled={saving}>Delete trade</button>
                : <span />}
              <div className="flex gap-2">
                <button className={btnGhost} onClick={closeTradeModal} disabled={saving}>Cancel</button>
                <button className={btnPrimary} onClick={saveTrade} disabled={saving}>
                  {saving ? <><Loader2 size={12} className="animate-spin" /> Saving…</> : 'Save trade'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Setup modal ─────────────────────────────────────────────────── */}
      {setupPrompt && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4" onClick={() => setSetupPrompt(false)}>
          <div className="bg-card border border-border rounded-2xl w-full max-w-sm shadow-2xl" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <h3 className="font-display font-black text-sm text-foreground">New setup</h3>
              <button onClick={() => setSetupPrompt(false)} className="text-muted-foreground hover:text-foreground cursor-pointer"><X size={16} /></button>
            </div>
            <div className="p-5">
              <label className={labelCls}>Setup name</label>
              <input className={inputCls} placeholder="e.g. ORB, VWAP reversal" value={newSetupName} onChange={e => setNewSetupName(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') saveNewSetup(); }} autoFocus />
            </div>
            <div className="flex justify-end gap-2 px-5 py-4 border-t border-border bg-secondary/20">
              <button className={btnGhost} onClick={() => setSetupPrompt(false)}>Cancel</button>
              <button className={btnPrimary} onClick={saveNewSetup}>Add setup</button>
            </div>
          </div>
        </div>
      )}

      {/* ── Note modal ──────────────────────────────────────────────────── */}
      {noteModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4" onClick={() => setNoteModal(null)}>
          <div className="bg-card border border-border rounded-2xl w-full max-w-md shadow-2xl" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <h3 className="font-display font-black text-sm text-foreground">{noteModal.id ? 'Edit note' : 'New note'}</h3>
              <button onClick={() => setNoteModal(null)} className="text-muted-foreground hover:text-foreground cursor-pointer"><X size={16} /></button>
            </div>
            <div className="p-5 space-y-4">
              <div><label className={labelCls}>Title (optional)</label><input className={inputCls} value={noteModal.title} onChange={e => setNoteModal(n => ({ ...n, title: e.target.value }))} /></div>
              <div><label className={labelCls}>Note</label><textarea className={cn(inputCls, 'resize-none')} rows={5} value={noteModal.text} onChange={e => setNoteModal(n => ({ ...n, text: e.target.value }))} autoFocus={!noteModal.id} /></div>
            </div>
            <div className="flex items-center justify-between px-5 py-4 border-t border-border bg-secondary/20">
              {noteModal.id
                ? <button className={btnDanger} disabled={saving} onClick={async () => { await deleteNote(noteModal.id); setNoteModal(null); }}>Delete</button>
                : <span />}
              <div className="flex gap-2">
                <button className={btnGhost} onClick={() => setNoteModal(null)} disabled={saving}>Cancel</button>
                <button className={btnPrimary} onClick={saveNote} disabled={saving}>
                  {saving ? <><Loader2 size={12} className="animate-spin" /> Saving…</> : 'Save'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Lightbox ────────────────────────────────────────────────────── */}
      {lightbox && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/85 backdrop-blur-sm p-4 cursor-zoom-out" onClick={() => setLightbox(null)}>
          <img src={lightbox} alt="" className="max-w-full max-h-full rounded-xl border border-border shadow-2xl" />
        </div>
      )}

      {/* ── Error toast ──────────────────────────────────────────────────── */}
      <ErrorToast message={apiError} onDismiss={() => setApiError('')} />
    </div>
  );
}

// ── Empty state ──────────────────────────────────────────────────────────────

function EmptyState({ onAdd }) {
  return (
    <div className="bg-card border border-border rounded-2xl p-12 text-center shadow-sm">
      <div className="w-12 h-12 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center mx-auto mb-4">
        <BookOpen size={22} className="text-primary" />
      </div>
      <h3 className="font-display font-black text-base text-foreground tracking-tight mb-2">Your ledger is empty</h3>
      <p className="text-sm text-muted-foreground font-semibold mb-6 max-w-xs mx-auto">Log your first stock, intraday or F&amp;O trade to see your analytics come alive.</p>
      <button className={btnPrimary} onClick={onAdd}><Plus size={13} /> Add your first trade</button>
    </div>
  );
}

// ── Overview ─────────────────────────────────────────────────────────────────

function Overview({ stats, enriched, chartStyle, onViewAll, onEdit }) {
  const recent = enriched.slice().sort((a, b) => (b.lastDate || '').localeCompare(a.lastDate || '')).slice(0, 7);
  const outcomeData = [{ name: 'Win', value: stats.wins }, { name: 'Loss', value: stats.losses }, { name: 'Breakeven', value: stats.flat }].filter(d => d.value > 0);

  return (
    <div className="space-y-6">
      {/* KPI row */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
        <StatCard label="Total trades" value={stats.total} sub={`${stats.openCount} open`} />
        <StatCard label="Win rate" value={`${stats.winRate.toFixed(1)}%`} valueClass="text-emerald-600 dark:text-emerald-400" />
        <StatCard label="Profit factor" value={stats.profitFactor === Infinity ? '∞' : stats.profitFactor.toFixed(2)} />
        <StatCard label="Total P&L" value={formatINR(stats.netPnl)} valueClass={PNL_CLS(stats.netPnl)} />
        <StatCard label="Expectancy" value={formatINR(stats.expectancy)} valueClass={PNL_CLS(stats.expectancy)} />
        <StatCard label="Avg R:R" value={stats.avgRR != null ? stats.avgRR.toFixed(2) : '—'} />
        <StatCard label="Best streak" value={`${stats.bestStreak}W`} valueClass="text-primary" />
      </div>

      {/* Charts row 1 */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="md:col-span-2 bg-card border border-border rounded-xl p-4 shadow-sm">
          <p className={labelCls}>Equity curve</p>
          <div className="h-48 mt-3">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={stats.curve} margin={{ top: 6, right: 6, left: -16, bottom: 0 }}>
                <defs><linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#3b82f6" stopOpacity={0.3} /><stop offset="100%" stopColor="#3b82f6" stopOpacity={0} /></linearGradient></defs>
                <CartesianGrid stroke={chartStyle.grid} strokeDasharray="4 4" vertical={false} />
                <XAxis dataKey="i" stroke={chartStyle.axis} tick={{ fontSize: 10 }} tickLine={false} axisLine={false} />
                <YAxis stroke={chartStyle.axis} tick={{ fontSize: 10 }} tickLine={false} axisLine={false} tickFormatter={v => `${Math.round(v / 1000)}k`} />
                <ReferenceLine y={0} stroke={chartStyle.grid} />
                <Tooltip {...chartStyle.tooltip} labelFormatter={(l, p) => p?.[0]?.payload?.date || ''} formatter={v => [formatINR(v), 'Equity']} />
                <Area type="monotone" dataKey="equity" stroke="#3b82f6" strokeWidth={2} fill="url(#eqGrad)" dot={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-card border border-border rounded-xl p-4 shadow-sm flex flex-col">
          <p className={labelCls}>Outcome split</p>
          <div className="flex-1 flex items-center gap-4 mt-3">
            <div className="relative w-28 h-28 shrink-0">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={outcomeData} dataKey="value" innerRadius={36} outerRadius={54} paddingAngle={2} strokeWidth={0}>
                    {outcomeData.map((d, i) => <Cell key={i} fill={PIE_COLORS[d.name]} />)}
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="font-mono text-lg font-bold text-foreground">{stats.total}</span>
                <span className="text-[9px] text-muted-foreground font-bold uppercase tracking-wider">trades</span>
              </div>
            </div>
            <div className="space-y-2 text-xs">
              {outcomeData.map(d => (
                <div key={d.name} className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ background: PIE_COLORS[d.name] }} />
                  <span className="text-muted-foreground font-semibold">{d.name}</span>
                  <span className="font-mono font-bold text-foreground ml-auto pl-2">{d.value}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Daily P&L + win by day + RR dist */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-card border border-border rounded-xl p-4 shadow-sm">
          <p className={labelCls}>Daily P&L</p>
          <div className="h-36 mt-3">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={stats.daily} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
                <CartesianGrid stroke={chartStyle.grid} strokeDasharray="4 4" vertical={false} />
                <XAxis dataKey="date" stroke={chartStyle.axis} tick={{ fontSize: 9 }} tickLine={false} axisLine={false} />
                <YAxis stroke={chartStyle.axis} tick={{ fontSize: 9 }} tickLine={false} axisLine={false} tickFormatter={v => `${Math.round(v / 1000)}k`} />
                <ReferenceLine y={0} stroke={chartStyle.grid} />
                <Tooltip {...chartStyle.tooltip} formatter={v => [formatINR(v), 'P&L']} />
                <Bar dataKey="pnl" radius={[3, 3, 0, 0]}>
                  {stats.daily.map((d, i) => <Cell key={i} fill={d.pnl >= 0 ? '#10b981' : '#f43f5e'} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-card border border-border rounded-xl p-4 shadow-sm">
          <p className={labelCls}>Win rate by day</p>
          <div className="h-36 mt-3">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={stats.winByDay} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
                <CartesianGrid stroke={chartStyle.grid} strokeDasharray="4 4" vertical={false} />
                <XAxis dataKey="day" stroke={chartStyle.axis} tick={{ fontSize: 9 }} tickLine={false} axisLine={false} />
                <YAxis stroke={chartStyle.axis} tick={{ fontSize: 9 }} tickLine={false} axisLine={false} tickFormatter={v => `${v}%`} />
                <Tooltip {...chartStyle.tooltip} formatter={v => [`${v}%`, 'Win rate']} />
                <Bar dataKey="rate" fill="#6366f1" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-card border border-border rounded-xl p-4 shadow-sm">
          <p className={labelCls}>R:R distribution</p>
          <div className="h-36 mt-3">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={stats.rrDist} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
                <CartesianGrid stroke={chartStyle.grid} strokeDasharray="4 4" vertical={false} />
                <XAxis dataKey="label" stroke={chartStyle.axis} tick={{ fontSize: 9 }} tickLine={false} axisLine={false} />
                <YAxis stroke={chartStyle.axis} tick={{ fontSize: 9 }} tickLine={false} axisLine={false} allowDecimals={false} />
                <Tooltip {...chartStyle.tooltip} />
                <Bar dataKey="count" fill="#8b5cf6" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Bottom row: recent trades + strategy + psychology + scorecard */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 bg-card border border-border rounded-xl shadow-sm overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-border">
            <p className={cn(labelCls, 'm-0')}>Recent trades</p>
            <button className="text-[10px] font-bold text-primary hover:underline cursor-pointer" onClick={onViewAll}>View all</button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="border-b border-border bg-secondary/30">
                <tr>{['Date', 'Symbol', 'Status', 'Side', 'Return', '%'].map(h => (
                  <th key={h} className="px-4 py-2.5 text-left text-[10px] font-bold uppercase tracking-wider text-muted-foreground whitespace-nowrap">{h}</th>
                ))}</tr>
              </thead>
              <tbody>
                {recent.map(t => (
                  <tr key={t.id} className="border-b border-border last:border-0 hover:bg-secondary/30 cursor-pointer transition-colors" onClick={() => onEdit(t)}>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-muted-foreground">{formatDate(t.lastDate)}</td>
                    <td className="px-4 py-2.5 font-bold text-primary text-[11px]">{t.symbol}</td>
                    <td className="px-4 py-2.5"><Pill className={STATUS_CLS[t.status]}>{t.status}</Pill></td>
                    <td className="px-4 py-2.5">{t.direction === 'LONG' ? <ArrowUpRight size={14} className="text-emerald-500" /> : <ArrowDownRight size={14} className="text-rose-500" />}</td>
                    <td className={cn('px-4 py-2.5 font-mono font-bold text-[11px]', PNL_CLS(t.pnl))}>{t.pnl >= 0 ? '+' : ''}{formatINR(t.pnl)}</td>
                    <td className={cn('px-4 py-2.5 font-mono text-[11px]', PNL_CLS(t.pnl))}>{t.returnPct.toFixed(2)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="space-y-4">
          <div className="bg-card border border-border rounded-xl p-4 shadow-sm">
            <p className={labelCls}>Trader scorecard</p>
            <div className="h-40 mt-2">
              <ResponsiveContainer width="100%" height="100%">
                <RadarChart data={stats.scorecard} outerRadius="68%">
                  <PolarGrid stroke={chartStyle.grid} />
                  <PolarAngleAxis dataKey="axis" tick={{ fontSize: 9, fill: chartStyle.axis }} />
                  <Radar dataKey="value" stroke="#6366f1" fill="#6366f1" fillOpacity={0.25} />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="bg-card border border-border rounded-xl p-4 shadow-sm space-y-3">
            <div>
              <p className={cn(labelCls, 'mb-1')}>Today</p>
              <div className={cn('font-mono text-xl font-bold', stats.todayTrades.length ? PNL_CLS(stats.todayPnl) : 'text-muted-foreground')}>
                {stats.todayTrades.length ? (stats.todayPnl >= 0 ? '+' : '') + formatINR(stats.todayPnl) : '—'}
              </div>
              <div className="text-[10px] text-muted-foreground font-semibold">{stats.todayTrades.length} trades · {stats.todayWins} wins</div>
            </div>
            <div className="flex items-center gap-2 pt-2 border-t border-border">
              <Brain size={13} className="text-primary shrink-0" />
              <span className="text-[11px] text-muted-foreground font-semibold flex-1">Discipline score</span>
              <span className="font-mono text-sm font-bold text-foreground">{stats.disciplineScore}%</span>
            </div>
            {stats.bestDay?.total > 0 && <p className="text-[10px] text-muted-foreground font-semibold">Best day: <span className="text-foreground font-bold">{stats.bestDay.day}</span> ({stats.bestDay.rate}% win rate)</p>}
            {stats.bestStrategy && <p className="text-[10px] text-muted-foreground font-semibold">Top strategy: <span className="text-foreground font-bold">{stats.bestStrategy.name}</span></p>}
          </div>
        </div>
      </div>

      {/* Strategy + Psychology */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-card border border-border rounded-xl shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-border"><p className={cn(labelCls, 'm-0')}>Strategy performance</p></div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="border-b border-border bg-secondary/30">
                <tr>{['Strategy', 'Trades', 'Win %', 'P&L', 'Avg R:R'].map(h => (
                  <th key={h} className="px-4 py-2.5 text-left text-[10px] font-bold uppercase tracking-wider text-muted-foreground whitespace-nowrap">{h}</th>
                ))}</tr>
              </thead>
              <tbody>
                {stats.strategyPerf.length === 0
                  ? <tr><td colSpan={5} className="px-4 py-8 text-center text-muted-foreground text-xs font-semibold">Tag your trades to see strategy performance.</td></tr>
                  : stats.strategyPerf.slice(0, 6).map(s => (
                    <tr key={s.name} className="border-b border-border last:border-0 hover:bg-secondary/30 transition-colors">
                      <td className="px-4 py-2.5 font-semibold text-foreground">{s.name}</td>
                      <td className="px-4 py-2.5 font-mono text-muted-foreground">{s.trades}</td>
                      <td className="px-4 py-2.5 font-mono">{s.winRate.toFixed(0)}%</td>
                      <td className={cn('px-4 py-2.5 font-mono font-bold', PNL_CLS(s.profit))}>{s.profit >= 0 ? '+' : ''}{formatINR(s.profit)}</td>
                      <td className="px-4 py-2.5 font-mono text-muted-foreground">{s.avgRR != null ? s.avgRR.toFixed(2) : '—'}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-card border border-border rounded-xl p-4 shadow-sm space-y-4">
          <div>
            <p className={labelCls}>Psychology</p>
            {stats.emotionPerf.length === 0
              ? <p className="text-xs text-muted-foreground font-semibold mt-2">Log an emotion on trades to see patterns here.</p>
              : <div className="space-y-2 mt-3">
                {stats.emotionPerf.map(e => (
                  <div key={e.name} className="flex items-center gap-3">
                    <span className="text-[11px] text-muted-foreground font-semibold w-16 shrink-0">{e.name}</span>
                    <div className="flex-1 h-1.5 bg-secondary rounded-full overflow-hidden">
                      <div className="h-full rounded-full transition-all" style={{ width: `${e.winRate}%`, background: e.winRate >= 60 ? '#10b981' : e.winRate >= 40 ? '#f59e0b' : '#f43f5e' }} />
                    </div>
                    <span className="font-mono text-[10px] font-bold text-muted-foreground w-8 text-right">{e.winRate}%</span>
                  </div>
                ))}
              </div>}
          </div>
          {stats.mistakeFreq.length > 0 && (
            <div className="pt-3 border-t border-border">
              <p className={labelCls}>Mistake frequency</p>
              <div className="space-y-2 mt-2">
                {stats.mistakeFreq.slice(0, 5).map(mk => (
                  <div key={mk.name} className="flex items-center gap-3">
                    <span className="text-[11px] text-muted-foreground font-semibold w-28 shrink-0">{mk.name}</span>
                    <div className="flex-1 h-1.5 bg-secondary rounded-full overflow-hidden">
                      <div className="h-full bg-rose-500/70 rounded-full" style={{ width: `${Math.min(100, (mk.count / stats.mistakeFreq[0].count) * 100)}%` }} />
                    </div>
                    <span className="font-mono text-[10px] font-bold text-muted-foreground w-4 text-right">{mk.count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Journal view ──────────────────────────────────────────────────────────────

function JournalView({ filtered, search, setSearch, filterMarket, setFilterMarket, filterStatus, setFilterStatus, onEdit, hasAny, onAdd }) {
  if (!hasAny) {
    return (
      <div className="bg-card border border-border rounded-2xl p-12 text-center shadow-sm">
        <h3 className="font-display font-black text-base text-foreground mb-2">No entries yet</h3>
        <p className="text-sm text-muted-foreground font-semibold mb-6">Trades you add will show up here as journal entries.</p>
        <button className={btnPrimary} onClick={onAdd}><Plus size={13} /> Add a trade</button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-48">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input className={cn(inputCls, 'pl-9')} placeholder="Search symbol…" value={search} onChange={e => setSearch(e.target.value)} />
        </div>
        <select className={cn(inputCls, 'w-32')} value={filterMarket} onChange={e => setFilterMarket(e.target.value)}><option>All</option><option>STOCK</option><option>OPTION</option><option>FUTURES</option></select>
        <select className={cn(inputCls, 'w-28')} value={filterStatus} onChange={e => setFilterStatus(e.target.value)}><option>All</option><option>WIN</option><option>LOSS</option><option>OPEN</option></select>
      </div>

      <div className="bg-card border border-border rounded-xl shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="border-b border-border bg-secondary/30">
              <tr>{['Date', 'Symbol', 'Status', 'Side', 'Qty', 'Avg entry', 'Avg exit', 'Hold', 'Return', 'Return %', ''].map(h => (
                <th key={h} className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-wider text-muted-foreground whitespace-nowrap">{h}</th>
              ))}</tr>
            </thead>
            <tbody>
              {filtered.length === 0
                ? <tr><td colSpan={11} className="px-4 py-10 text-center text-muted-foreground font-semibold">No trades match these filters.</td></tr>
                : filtered.map(t => (
                  <tr key={t.id} className="border-b border-border last:border-0 hover:bg-secondary/30 cursor-pointer transition-colors" onClick={() => onEdit(t)}>
                    <td className="px-4 py-3 font-mono text-[11px] text-muted-foreground">{formatDate(t.lastDate)}</td>
                    <td className="px-4 py-3 font-bold text-primary text-[11px]">{t.symbol}</td>
                    <td className="px-4 py-3"><Pill className={STATUS_CLS[t.status]}>{t.status}</Pill></td>
                    <td className="px-4 py-3">{t.direction === 'LONG' ? <ArrowUpRight size={14} className="text-emerald-500" /> : <ArrowDownRight size={14} className="text-rose-500" />}</td>
                    <td className="px-4 py-3 font-mono text-foreground">{t.entryQty}</td>
                    <td className="px-4 py-3 font-mono text-muted-foreground">{formatINR(t.avgEntry)}</td>
                    <td className="px-4 py-3 font-mono text-muted-foreground">{t.exitQty ? formatINR(t.avgExit) : '—'}</td>
                    <td className="px-4 py-3 font-mono text-muted-foreground">{formatHold(t.holdMs)}</td>
                    <td className={cn('px-4 py-3 font-mono font-bold text-[11px]', PNL_CLS(t.pnl))}>{t.pnl >= 0 ? '+' : ''}{formatINR(t.pnl)}</td>
                    <td className={cn('px-4 py-3 font-mono text-[11px]', PNL_CLS(t.pnl))}>{t.returnPct.toFixed(2)}%</td>
                    <td className="px-4 py-3 text-muted-foreground"><Pencil size={12} /></td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// ── Notes ─────────────────────────────────────────────────────────────────────

function Notes({ notes, onEdit, onDelete, onAdd }) {
  if (!notes.length) {
    return (
      <div className="bg-card border border-border rounded-2xl p-12 text-center shadow-sm">
        <div className="w-12 h-12 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center mx-auto mb-4">
          <StickyNote size={22} className="text-primary" />
        </div>
        <h3 className="font-display font-black text-base text-foreground mb-2">No notes yet</h3>
        <p className="text-sm text-muted-foreground font-semibold mb-6">Jot down market observations, plans or reminders here.</p>
        <button className={btnPrimary} onClick={onAdd}><Plus size={13} /> Add a note</button>
      </div>
    );
  }
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
      {notes.map(n => (
        <div key={n.id} className="bg-card border border-border rounded-xl p-4 shadow-sm cursor-pointer hover:shadow-md hover:border-primary/25 transition-all" onClick={() => onEdit(n)}>
          <div className="flex items-start justify-between gap-2 mb-2">
            <span className="font-bold text-sm text-foreground leading-tight">{n.title || 'Untitled'}</span>
            <button className="text-muted-foreground hover:text-destructive transition-colors cursor-pointer shrink-0" onClick={e => { e.stopPropagation(); onDelete(n.id); }}>
              <Trash2 size={13} />
            </button>
          </div>
          <p className="text-xs text-muted-foreground font-semibold leading-relaxed whitespace-pre-wrap">{n.text.length > 140 ? n.text.slice(0, 140) + '…' : n.text}</p>
          <div className="font-mono text-[10px] text-muted-foreground mt-3 pt-3 border-t border-border">{formatDate(n.createdAt)}</div>
        </div>
      ))}
    </div>
  );
}
