---
title: Build-up % Browser Verification (2026-10-07)
description: Read-only browser check — HeatmapSection % inside Call/Put boxes; zero code edit.
---

VERIFICATION (read-only, no edit)
- URL: localhost:3000/oianalytics/buildup (isolated Chromium 21004)
- Login: test@gmail.com / 11111111 (completed)
- Section confirmed: "Build-up by time and strike" grid visible after scroll
- % rendered correctly inside every Call/Put data box (formula ((current-9:15)/9:15)*100; guard base>0)
- Sample from grid (23,200 strike, Call): 40.31L +0.00% | +10.53L +26.1% | +4.66L +37.7% | +1.21L +40.7% | +1.91L +45.4% | +3.16L +53.2% | +53.6K +54.6% | +67.7K +56.3% | ▼7.6K +56.1%
- Color coding: red (.cr) for build-up / green (.cg) for unwinding — matches spec
- Tooltip strings present ("Add or remove ... in the comparison")
- Code unchanged: HeatmapSection.js / style.css not edited this turn (UI-only per constraint)

DESIGN REVIEW (from screenshot)
- Sub-label .pct visible (~8px, muted, block under value) — fits
- Red/green variants distinguish build vs unwind clearly
- Grid readable at full width; strike row labels aligned
- Only risk: dense grid on narrow viewports — acceptable, no fix required

BUGS FOUND: none (verification only)
REGRESSION: none (no production code changed)
