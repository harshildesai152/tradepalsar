---
target: stock oi page
total_score: 24
p0_count: 1
p1_count: 2
timestamp: 2026-08-02T18-26-10Z
slug: frontend-src-components-pages-stockoidashboard-js
---
Method: dual-agent (A: design review · B: detector + contrast evidence)
Browser inspection unavailable — route is auth-gated (HTTP 307 → /login). All findings are static analysis.

## Design Health Score

| # | Heuristic | Score | Key Issue |
|---|-----------|-------|-----------|
| 1 | Visibility of System Status | 3 | Skeletons cover only OiCurve + SnapshotTable; three blocks pop in cold, shifting layout mid-load |
| 2 | Match System / Real World | 3 | Strong domain framing (K/L/Cr, "Prev close"), undercut by raw backend label `"11:15 -> CZ Breakout"` with ASCII arrow |
| 3 | User Control and Freedom | 2 | No range reset; no date picker despite backend `?date=` support; useEffect stomps user's range on data change |
| 4 | Consistency and Standards | 2 | Page speaks two vocabularies — Call/Put in 6 components, Bulls/Bears in 2, mapping never shown on screen |
| 5 | Error Prevention | 3 | Handle-crossing clamped, div-by-zero guarded, `/minute` degrades gracefully; but bias can silently read outside the stated range |
| 6 | Recognition Rather Than Recall | 2 | "Change" means three different things unlabelled; ±5% threshold invisible; Bulls/Bears requires recall |
| 7 | Flexibility and Efficiency | 2 | No URL state, no date param, no preset ranges, no compare, no auto-refresh |
| 8 | Aesthetic and Minimalist Design | 3 | Genuinely restrained composition; loses a point to eleven identical micro-labels and DistributionDonut restating two numbers six ways |
| 9 | Error Recovery | 3 | `role="alert"`, named symbol, actionable copy; NoDataState enumerates causes. No retry button |
| 10 | Help and Documentation | 1 | Zero. No PCR tooltip, no Bulls/Bears key, no threshold explanation, no data-freshness disclosure |
| **Total** | | **24/40** | **Acceptable — significant improvements needed** |

## Anti-Patterns Verdict

**Does this look AI-generated? No.** Checked every marker: no identical card grid (composition genuinely varies), no hero-metric template (the verdict leads with a sentence, not a number), no gradient text, no glassmorphism, no side-stripe borders. The tell that a human wrote this: the contrast comment computing emerald-600 at 3.77:1 and stepping to 700, and the z-index comment describing a hand-found thumb-grab bug.

The one real slop tell: **eleven identical micro-labels**. Section headings and in-card field labels share one style, so nothing outranks anything. DESIGN.md sanctions the micro-label as "gauge marking", so it is system-compliant — but there is no second heading tier on the page.

**Deterministic scan**: 12 findings, all severity `advisory`, all one rule (`design-system-font-size`), all in StockOiDashboard.js. Zero non-advisory. `page.js` clean. These flag 9/10/11px — which appear **493 times across 40 component files**, i.e. the house convention. This is a DESIGN.md documentation gap, not page drift.

**Contrast (computed)**: all text PASSES AA in both themes — CALL_TEXT 6.03:1 light / 5.90:1 dark, PUT_TEXT 5.36:1 light / 8.71:1 dark, muted-foreground 5.48:1 light / 6.82:1 dark. Chart strokes pass the 3:1 graphics bar in both themes. Note: the dark card is `#141d2d`, not the `#2a2f3d` used in an earlier estimate.

**Visual overlays**: none. Injection not attempted — route is auth-gated.

## Overall Impression

The engineering craft is above average and the accessibility work is real: Direction-Never-Alone is enforced across four independent components with zero lapses, the dual-range slider is built on native inputs with focus-visible, coarse-pointer sizing, and `aria-valuetext`. The empty and no-data states are genuinely well-written.

The deficit is **semantic, not visual**. The page computes several different things, calls them all "change", and never tells the user which is which. The single biggest opportunity: make every number declare its basis, and pick one vocabulary.

## What's Working

1. **Direction-Never-Alone enforced with unusual rigour.** `Delta` pairs every value with an arrow AND a sign; ChangeBars repeats the arrow in its footer rather than trusting bar direction; DifferenceBlocks adds a text pill; DistributionDonut glosses PCR in words. Four components, four non-colour cues, zero lapses. Most production dashboards fail this somewhere.

2. **The dual-range slider is properly engineered.** Two native `<input type="range">` rather than a div-and-mousemove reimplementation, so keyboard/focus/touch come free. `pointer-events` arbitration, `:focus-visible` on both vendor pseudo-elements, `@media (pointer: coarse)` 18→24px bump, `aria-valuetext` fixing the "555" announcement.

3. **Differentiated, informative empty states.** EmptyState teaches the thesis in two sentences and offers quick-pick chips; NoDataState names the symbol, the date, and enumerates two causes. SnapshotTable's zero-row case gives an actionable instruction. Exemplary microcopy.

## Priority Issues

### [P0] "Change" means three different things with no disclosure
**What.** Three bases coexist unlabelled: vs **previous close** (BiasVerdict, SnapshotTable, ChartTooltip); vs **range start** (ChangeBars — `edge.put_oi - start.put_oi`); and a **hybrid** in DifferenceBlocks where the backend returns `abs = later - earlier` but `pct = d / prev_day_base`, so the absolute and the percentage in one parenthetical do not share a denominator.
**Why it matters.** A trader reads "▲ +4.8L" in the verdict and "▲ +1.2L" in ChangeBars for the same stock, same green, and concludes the data is broken — or doesn't notice and sizes a position off the wrong magnitude.
**Fix.** Append the basis to every heading, matching SnapshotTable's existing pattern: ChangeBars → "OI change in range · vs {from}"; DistributionDonut → "OI distribution · at {to}"; DifferenceBlocks → either drop the pct or relabel it "(% of prev close)".
**Suggested command:** `/impeccable clarify`

### [P1] Bulls/Bears used without ever defining the mapping
**What.** ChangeBars and DistributionDonut say Bulls/Bears; every other component says Call/Put. The code comment claims "the mapping is spelled out in the card labels" — it is not spelled out anywhere in rendered output. The only bridge is `BULL_HEX = PUT_STROKE`, i.e. **the mapping is carried by colour alone** — precisely what DESIGN.md's Direction-Never-Alone Rule forbids, and it breaks for a deuteranope. Internal inconsistency too: "Bulls Total OI" in the legend vs "Total Bulls OI" in the footer of the same card.
**Why it matters.** "Bears Chg ▲ +2.1L" reads as bearishness increasing to a novice and call-OI rising to an expert. PRODUCT.md explicitly targets traders newer to F&O who should "stay oriented."
**Fix.** Pick one vocabulary. Keep Call/Put primary (matches the data, matches OiBuildUp.js), demote Bulls/Bears to a gloss — "Put OI (Bulls)". Or add a one-line key under the heading.
**Suggested command:** `/impeccable clarify`

### [P1] The ±5% verdict threshold is invisible, uncalibrated, and can contradict the slider
**What.** `readBias` hard-codes `spread >= 5`. Three compounding problems: the threshold is never shown; it is a hard cliff with no hysteresis (4.9% vs 5.1% flips the largest text on the page); and it is fed by `latest`, which **falls back to the full-day last snapshot when the range contains no fixed snapshot** — verified in code. Since snapshots are 15–60 min apart, any window under ~60 min hits this. The verdict then describes 15:30 while the slider states "Everything below reflects 11:30 – 11:45."
**Why it matters.** The verdict is the page's peak moment and primary value claim. An unexplained threshold silently sourcing data from outside the stated window is a trust failure on a screen where money is at stake.
**Fix.** Show the spread and rule ("Put OI leads by 7.3 pts; tilt needs 5"). Add a marginal tier so the tint itself signals confidence. When `rangeSnapshots` is empty, badge the verdict "Read as of 15:30 — outside your selected range" or suppress it.
**Suggested command:** `/impeccable clarify`

### [P2] Two charts break silently at range edges; the curve vanishes entirely
**What.** Verified: `OiCurve` does `if (!series.length) return null` but is rendered ungated, so a range with zero minute-points makes the whole curve card disappear with no explanation. DistributionDonut with an empty range renders an **empty donut with no slices and no empty-state copy**; ChangeBars renders two zero bars. A single-point range makes both changes exactly 0 with up-arrows — "flat" is indistinguishable from "no window." SnapshotTable handles this identical case gracefully; the pattern exists on the page and simply wasn't applied to the charts.
**Why it matters.** Cards that look broken rather than saying "no data in this window" read as a product defect during a live session.
**Fix.** Apply SnapshotTable's empty-state pattern to OiCurve, ChangeBars and DistributionDonut. Enforce a minimum sensible window.
**Suggested command:** `/impeccable harden`

### [P2] PCR gloss is inverted at zero call OI
**What.** Verified: `pcr = bearOi ? bullOi / bearOi : 0`. When call OI is zero, PCR renders `0.00` and the gloss `pcr < 1` prints **"Calls lead — resistance"** — exactly backwards. Zero call OI means puts dominate absolutely.
**Why it matters.** A directional claim that inverts at an edge case, stated in plain English next to a number, is worse than no claim.
**Fix.** Handle the zero branch explicitly: no calls written → "Puts only — no call resistance", and suppress the numeric PCR rather than printing 0.00.
**Suggested command:** `/impeccable harden`

### [P2] No loading state for three of six blocks; layout shifts on every load
**What.** OiCurve and SnapshotTable render skeletons; BiasVerdict, the slider, ChangeBars/DistributionDonut and DifferenceBlocks are gated on `hasData` with no loading branch. The page grows by a verdict block + slider + two 200px charts + a 3-col grid mid-load.
**Why it matters.** Content jumping under the cursor during live market hours is how a trader mis-clicks. DESIGN.md's register is "calm under live-market pressure."
**Fix.** Reserve height for all blocks during load, or gate the whole results region on `!loading` behind one unified skeleton.
**Suggested command:** `/impeccable polish`

Note: Assessment A flagged `h-65` as an invalid Tailwind class collapsing the skeleton to zero height. **False positive** — this project is Tailwind v4 with dynamic spacing (`--spacing: 0.25rem`), so `h-65` = 260px, matching the chart exactly.

## Persona Red Flags

**Alex (power user, 6 hours a day, keyboard-first)**: No URL state — symbol and range live in `useState`, so he cannot bookmark a stock, open four in tabs, or paste a read into team chat; every session restarts from empty. No date picker despite the backend accepting `?date=YYYY-MM-DD` — he cannot review yesterday, a workflow PRODUCT.md explicitly names. His range resets under him: `useEffect(..., [dataMin, dataMax])` snaps a deliberate 10:15–11:00 window back to full-day whenever the feed extends. No preset ranges — every window is two drags. No auto-refresh on a live intraday page.

**Sam (screen reader + keyboard only)**: The `aria-live` region announces only the time window — moving a handle rewrites the verdict, both charts, the table and the difference cards, none announced. All three charts are opaque SVG: no `role="img"`, no `aria-label`, no title/desc. ChangeBars and DistributionDonut at least restate values as text; **OiCurve has no text alternative at all**, so the intraday build-up does not exist for Sam. The two prev-close `ReferenceLine` markers are distinguished **solely by stroke colour** with no inline label — a deuteranope sees two identical dashed lines.

**Riley (stress tester)**: `toMin` does `t.split(":")` with no guard — the backend explicitly emits `"time": null` for missing event snapshots, and only the `has_data` filter currently prevents a white-screen; there is no error boundary. When `pct` is null (a stock with no prior-day OI, which the backend produces), `readBias` returns null and **the entire verdict block silently vanishes** with no explanation. `/api/oi` failure is swallowed by `.catch(() => {})`, leaving an empty datalist and no quick-pick chips — a first-timer sees "Pick a stock" with nothing to pick. The 1-second clock re-renders the whole dashboard and four Recharts trees every second.

## Minor Observations

- Four precision conventions on one page: `PCT` 1dp, `share()` 2dp, `pcr.toFixed(2)`, `formatOi` 1dp.
- DistributionDonut prints raw `toLocaleString("en-IN")` digits while every other OI figure uses K/L/Cr — two formats ~40px apart, undeclared.
- BiasVerdict's `<h2>` is the micro-label "Today's read" while the actual verdict is a `<p>` — the document outline names the label, not the claim. No `<h1>` in the page content.
- "Bulls Total OI" vs "Total Bulls OI" — same card, inverted word order.
- DifferenceBlocks renders ASCII `->` in a UI that elsewhere uses `&rsquo;`, `&middot;`, `–`, `▲`. Labels up to 21 chars with no `truncate` against a status pill at `sm:grid-cols-2`.
- `hover:opacity-90` on the primary button rather than DESIGN.md's specified `bg-primary/90`.
- Inconsistent focus treatment: `ring-offset-2` on the Analyse button, plain `focus:ring-2` on the input and chips.
- Motion is fully compliant — globals.css has a global `prefers-reduced-motion` block and every Recharts component sets `isAnimationActive={false}`.

## Questions to Consider

1. **If BiasVerdict is the only thing a trader reads — and on a live-pressure screen it is — why does the rest of the page not function as evidence for it?** ChangeBars, DistributionDonut and DifferenceBlocks each re-derive a directional lean using a *different* basis, so the page can quietly disagree with itself: the verdict can say "Balanced writing" while four "Put led" pills and "Puts lead — support" sit below it.

2. **The slider is the most engineered component here — who asked for it?** Fixed snapshots are 15–60 min apart, the verdict falls back to full-day when a window contains none, and ChangeBars' meaning changes with every drag. Three preset buttons would cover the real windows, give every card a stable basis, and need no ARIA workarounds.

3. **Bulls/Bears appears in exactly the two components whose numbers are least trustworthy** — the only two with no empty state, no basis label, and an inverted PCR gloss at zero. Is that vocabulary an editorial decision, or a tell that those cards were built to a different spec?
