---
name: Trading Platform
description: An intraday F&O cockpit where proprietary SP/CZ math reads clean, calm, and trustworthy.
colors:
  primary: "oklch(0.58 0.2 255)"
  primary-foreground: "oklch(0.99 0.005 255)"
  accent: "oklch(0.74 0.13 195)"
  background: "oklch(0.985 0.006 95)"
  foreground: "oklch(0.21 0.03 260)"
  card: "oklch(1 0 0)"
  secondary: "oklch(0.95 0.012 250)"
  muted: "oklch(0.955 0.008 250)"
  muted-foreground: "oklch(0.52 0.03 260)"
  border: "oklch(0.9 0.012 255)"
  destructive: "oklch(0.6 0.23 27)"
  up-emerald: "oklch(0.7 0.17 158)"
  down-rose: "oklch(0.64 0.22 16)"
  dark-background: "oklch(0.18 0.03 262)"
  dark-card: "oklch(0.23 0.035 262)"
typography:
  display:
    fontFamily: "Sora, ui-sans-serif, system-ui, sans-serif"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "-0.02em"
  body:
    fontFamily: "DM Sans, ui-sans-serif, system-ui, sans-serif"
    fontWeight: 400
    fontSize: "0.875rem"
    lineHeight: 1.5
    letterSpacing: "normal"
  micro-label:
    fontFamily: "DM Sans, ui-sans-serif, system-ui, sans-serif"
    fontWeight: 800
    fontSize: "0.625rem"
    letterSpacing: "0.08em"
rounded:
  sm: "10px"
  md: "12px"
  lg: "14px"
  xl: "18px"
  "2xl": "22px"
  full: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "20px"
  xl: "32px"
components:
  button-default:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.primary-foreground}"
    rounded: "{rounded.full}"
    padding: "8px 16px"
  button-default-hover:
    backgroundColor: "oklch(0.58 0.2 255 / 0.9)"
    textColor: "{colors.primary-foreground}"
    rounded: "{rounded.full}"
  button-hero:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.primary-foreground}"
    rounded: "{rounded.full}"
    padding: "14px 24px"
  button-outline:
    backgroundColor: "oklch(1 0 0 / 0.75)"
    textColor: "{colors.foreground}"
    rounded: "{rounded.full}"
    padding: "14px 24px"
  card:
    backgroundColor: "{colors.card}"
    textColor: "{colors.foreground}"
    rounded: "{rounded.2xl}"
    padding: "16px"
  chip-primary:
    backgroundColor: "oklch(0.58 0.2 255 / 0.1)"
    textColor: "{colors.primary}"
    rounded: "{rounded.full}"
    padding: "4px 12px"
---

# Design System: Trading Platform

## 1. Overview

**Creative North Star: "The Clear Signal"**

Signal over noise. The proprietary Strength-of-Price and consolidation-zone numbers are the product, so the entire surface exists to make them read instantly and be trusted at a glance. A warm off-white canvas (`oklch(0.985 0.006 95)`) holds pure-white cards; a single electric-blue accent marks what is live, selected, or actionable; and emerald/rose carry direction. Everything else is deliberately quiet so the data is the loudest thing on screen.

The register is a **product cockpit, not a marketing page**. It stays calm under live-market pressure: glanceable on the fast-scan surfaces (Sector Scope, Signals), denser and more detailed on the analysis surfaces (SP breakouts, consolidation zones, OI buildup, journal). The chrome is soft and approachable — pill-shaped controls (`rounded-full`), gently rounded cards (14–22px radii), whisper-light shadows — so a trader newer to F&O feels oriented, never walled out by a hostile terminal. Depth without intimidation.

This system explicitly rejects the generic "Orbit / one workspace" SaaS-template look it shipped on (gradient hero, decorative electric-blue marketing fluff), the cluttered legacy broker terminal (tiny fonts, clashing colors, density for its own sake), the gamified retail app (confetti, oversized dopamine buttons, meme-stock hype), and the crypto neon dashboard (purple/neon gradients, glowing cards).

**Key Characteristics:**
- Warm off-white canvas, pure-white cards, one electric-blue accent
- Emerald = up, rose = down — never the sole carrier of meaning
- Soft geometry: pills and 14–22px card radii, near-flat elevation
- Sora display over DM Sans body; dense uppercase micro-labels as gauge markings
- App-shell layout: fixed sidebar + header on desktop, bottom nav on mobile
- Full light/dark parity

## 2. Colors

A restrained, cool-neutral palette anchored by one electric-blue voice, with emerald/rose reserved strictly for market direction.

### Primary
- **Electric Blue** (`oklch(0.58 0.2 255)`): The single accent voice. Primary buttons, the current selection, active nav, focus rings, live-status dots, and links. Used at low opacity (`/5`–`/20`) for tinted chips, icon wells, and selected-row backgrounds. It marks *state and action only* — never decoration.
- **Primary Foreground** (`oklch(0.99 0.005 255)`): Near-white text/icons on filled electric-blue surfaces.

### Secondary
- **Aqua Accent** (`oklch(0.74 0.13 195)`): A cool cyan used sparingly as the second chart series and occasional secondary highlight. Not a general-purpose accent; blue owns that role.

### Semantic Direction
- **Up Emerald** (`oklch(0.7 0.17 158)`, Tailwind `emerald-500`/`emerald-600`): Positive change, gainers, bullish strength. Text, fills, and tinted backgrounds (`emerald-50`/`emerald-950`).
- **Down Rose** (`oklch(0.64 0.22 16)`, Tailwind `rose-500`/`rose-600`): Negative change, losers, bearish strength. Text, fills, and tinted backgrounds (`rose-50`/`rose-950`).
- **Destructive** (`oklch(0.6 0.23 27)`): Error and destructive-action states only — distinct from bearish direction, which is rose.

### Neutral
- **Deep Ink Navy** (`oklch(0.21 0.03 260)`): Primary text and headings. The near-black ink end of the ramp.
- **Muted Slate** (`oklch(0.52 0.03 260)`): Secondary text, labels, captions. Passes AA on white/card; do not push it lighter.
- **Warm Off-White** (`oklch(0.985 0.006 95)`): The body/sidebar canvas.
- **Pure White** (`oklch(1 0 0)`): Card, panel, and popover surfaces — one step brighter than the canvas to layer without shadow.
- **Cool Secondary/Muted** (`oklch(0.95 0.012 250)` / `oklch(0.955 0.008 250)`): Hover fills, inactive chips, toolbar wells.
- **Border** (`oklch(0.9 0.012 255)`): Hairline separators and card outlines. The primary depth cue in place of shadow.

### Dark Mode
A deep blue-charcoal canvas (`oklch(0.18 0.03 262)`) with lifted cards (`oklch(0.23 0.035 262)`), brighter primary (`oklch(0.68 0.18 255)`), and translucent white borders (`oklch(1 0 0 / 10%)`). Emerald/rose shift to their lighter 400 steps for contrast on dark. Full parity is required — every surface ships both.

### Named Rules
**The One Voice Rule.** Electric blue is the only decorative-strength color, and it appears on ≤10% of any screen. If two things are blue, one of them is wrong. Its rarity is what makes "this is live / selected / actionable" instant.

**The Direction-Never-Alone Rule.** Emerald and rose signify up/down, but color is never the sole cue. Every directional value pairs with a sign (`+`/`−`), arrow, or label so a color-blind user reads the same information. Green/red alone is forbidden.

## 3. Typography

**Display Font:** Sora (with `ui-sans-serif, system-ui, sans-serif`)
**Body Font:** DM Sans (with `ui-sans-serif, system-ui, sans-serif`)

**Character:** Two related-but-distinct geometrics on a weight-contrast axis. Sora is wider and more architectural for headings; DM Sans is tighter and warmer for reading and dense data. Headings (`h1`–`h4`) run Sora at `-0.02em` tracking; body and all numeric data run DM Sans.

### Hierarchy
- **Display** (Sora, 700–800, `-0.02em`): Page and section titles in the header bar. Fixed rem sizing — this is product UI, not a fluid marketing hero.
- **Title** (Sora, 600–700, ~1rem): Card and panel headings.
- **Body** (DM Sans, 400–500, 0.875rem, 1.5): Descriptions and inline text. Cap prose at 65–75ch; tables and data may run denser.
- **Data** (DM Sans, 500–600, tabular): Prices, percentages, SP/CZ values. Weight, not color, carries emphasis in a number unless it is directional.
- **Micro-Label** (DM Sans, 800, 0.625–0.6875rem, `0.08em`, UPPERCASE): The signature. Section kickers, column heads, status tags ("SP BREAKOUTS", "REFRESH SCANNERS"). Read as instrument-panel gauge markings.

### Named Rules
**The Gauge-Marking Rule.** The uppercase-black micro-label is a deliberate, high-density instrument style — but it is a garnish, not a body style. Use it for structural labels and status only. Never set a sentence, a value, or reading copy in it.

## 4. Elevation

Near-flat by default. Depth comes from **tonal layering and hairline borders**, not shadow: the warm off-white canvas sits behind pure-white cards outlined in a `border` hairline. Shadows are a whisper — present for the faintest lift, never for drama.

### Shadow Vocabulary
- **Resting card** (`box-shadow: shadow-sm`): The default card/panel lift. Barely-there.
- **Control micro-lift** (`shadow-3xs` / `shadow-xs`): Secondary buttons and toolbar controls.
- **Hero / floating** (`shadow-md`, primary buttons `shadow-md shadow-primary/20`): Reserved for the primary CTA and genuinely floating elements.
- **Mobile bottom nav** (`0 -4px 12px rgba(0,0,0,0.05)`): An upward hairline shadow separating the fixed bottom nav.

### Named Rules
**The Border-Before-Shadow Rule.** When separating two surfaces, reach for a `border` hairline or a tonal step first. A shadow is earned only by something that genuinely floats (primary CTA, dropdown, the mobile nav). Legacy-broker heavy shadows are forbidden.

## 5. Components

Soft, approachable, consistent. Same pill shape, same control vocabulary, screen to screen.

### Buttons
- **Shape:** Fully pill (`rounded-full`), `font-semibold`, `transition-all 200ms`, `disabled:opacity-50`. Canonical variants live in `components/ui/button.js`.
- **Default:** `bg-primary` / `text-primary-foreground`, `padding 8px 16px`. Hover: `bg-primary/90`.
- **Hero:** `bg-primary` with `shadow-md shadow-primary/20`, `padding 14px 24px` (size `xl`). Hover: `opacity 90%`. The single loudest action on a surface.
- **Outline (heroOutline):** `border` + `bg-card/75` / `text-foreground`, hover `bg-muted`. The quiet secondary.
- **Utility button:** `bg-card border border-border rounded-lg` with a micro-label, `shadow-3xs`, hover `bg-secondary` — the small toolbar action ("Refresh Scanners").

### Chips / Tags
- **Style:** `rounded-full`, tinted `bg-primary/5–/10` with `border-primary/10–/20` and `text-primary`; or emerald/rose tinted for direction tags. Micro-label type.
- **State:** Selected = solid-ish `bg-primary/10` + `text-primary`; unselected = `bg-secondary` / `text-muted-foreground`.

### Cards / Containers
- **Corner Style:** `rounded-xl` (18px) to `rounded-2xl` (22px).
- **Background:** `bg-card` (pure white) on the off-white canvas.
- **Elevation:** `shadow-sm`; lean on the `border` hairline for separation.
- **Border:** `border border-border` hairline, always.
- **Padding:** `16px` dense panels, up to `32px` for spacious/empty states.
- Never nest a card inside a card.

### Inputs / Fields
- **Style:** `bg-card` or `bg-secondary`, `border border-border`, pill or `rounded-lg`. Canonical `SearchField`, `DatePicker`, `Dropdown` in `components/ui`.
- **Focus:** `focus:ring-2 focus:ring-primary` (electric-blue ring). Every interactive control shows a visible focus ring.
- **Disabled:** `opacity-50`, pointer-events off.

### Navigation
- **Desktop:** Fixed collapsible `Sidebar` + a sticky `Header` (page title, live IST clock, notifications) above a scrolling `main`. Active item = `text-primary` with an accent border; inactive = `text-muted-foreground`, hover `text-foreground`.
- **Mobile:** Fixed bottom `nav` (`z-40`, `h-16`), `bg-card` with a top hairline shadow; active tab = `text-primary` + top accent border. Icons `1.8` stroke, `text-[9px]` labels.

### Signature: SP / Direction Cell
The recurring atom across every scanner: a stock/sector row showing symbol, LTP, and a directional value. The percentage carries a sign and emerald/rose color together; SP values read in tabular DM Sans with weight for emphasis. This cell is where "The Direction-Never-Alone Rule" is enforced most.

## 6. Do's and Don'ts

### Do:
- **Do** keep electric blue (`oklch(0.58 0.2 255)`) to ≤10% of any screen — state and action only. (The One Voice Rule.)
- **Do** pair every emerald/rose value with a sign, arrow, or label so direction survives color blindness. (The Direction-Never-Alone Rule.)
- **Do** separate surfaces with a `border` hairline or a tonal step before reaching for shadow. (The Border-Before-Shadow Rule.)
- **Do** use `rounded-full` for controls and 14–22px radii for cards; keep the chrome soft and approachable.
- **Do** reserve the uppercase-black micro-label for structural labels and status only. (The Gauge-Marking Rule.)
- **Do** ship every surface in both light and dark with full parity, and honor `prefers-reduced-motion`.
- **Do** keep numeric data in tabular DM Sans; emphasize with weight, not color (unless directional).

### Don't:
- **Don't** reintroduce the generic "Orbit / one workspace" SaaS-template look — gradient hero, decorative electric-blue marketing fluff.
- **Don't** use `background-clip: text` gradient text (the legacy `.text-gradient` / `--gradient-text` in `globals.css` is the placeholder landing's; retire it, don't reuse it).
- **Don't** drift toward a cluttered legacy-broker terminal: tiny illegible fonts, clashing colors, heavy shadows, density with no purpose.
- **Don't** gamify: no confetti, no oversized dopamine green/red buttons, no meme-stock hype styling.
- **Don't** go crypto-neon: no purple/neon gradients, glowing cards, or "to the moon" treatments.
- **Don't** signal direction by color alone; never rely on green vs. red with no second cue.
- **Don't** use a second decorative accent color alongside electric blue.
- **Don't** nest cards, and don't use a colored `border-left` stripe as an accent.
- **Don't** push muted text lighter than `oklch(0.52 0.03 260)` for "elegance" — body/label text must clear 4.5:1.
