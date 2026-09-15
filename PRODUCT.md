## Terminal 1: Start Backend

cd F:\tradepalsar\apps\backend
uvicorn app.main:app --reload --port 8000

## Terminal 2: Start Frontend

cd F:\tradepalsar\apps\frontend
npm run dev


## Terminal 3: Start ngrok Tunnel

cd F:\tradepalsar
ngrok http 3000





# Product

## Register

product




## Platform

web

## Users

Paying subscribers who trade Indian-market intraday F&O (Nifty, Bank Nifty, and the broader F&O universe). They're at the screen during live market hours making time-sensitive decisions, and they range from experienced traders to newer ones stepping up from cash to derivatives. The primary job shifts by screen: live-scan surfaces (Sector Scope, signals) are for fast, glanceable decisions during the session; analysis surfaces (Strength-of-Price, consolidation zones, OI buildup, journal) are for deeper study before and around trades. Design should respect both modes rather than force one register across every screen.

## Product Purpose

An integrated intraday F&O cockpit built around a proprietary calculation edge. It ranks sectors by live strength, drills into the strongest or weakest stocks inside them, and layers Strength-of-Price (SP) and consolidation-zone (CZ) math on top to time entries. Signals, OI analytics, a trade journal, and a watchlist round out the workflow. Success is a trader opening it at 9:15, trusting the numbers, and finding their trade candidates faster and with more conviction than stitching together five other tools would allow.

## Positioning

The SP and CZ calculations are the edge. Every screen exists to make those numbers trustworthy, legible, and fast to act on — this is a math-driven entry-timing tool, not a generic charting or watchlist app.

## Brand Personality

Clear and approachable: powerful without being intimidating. It carries real analytical depth but stays calm, legible, and welcoming — a newer F&O trader should feel oriented, not walled out by terminal jargon. Confident and precise in how it presents numbers; never hyped, never noisy. Composure under live-market pressure is the tone.

## Anti-references

Not the generic SaaS template it currently ships as — the "Orbit / one workspace" create-next-app landing (cream canvas, gradient hero, electric-blue marketing fluff) is placeholder scaffolding, not the brand. Not a cluttered legacy broker terminal: no tiny fonts, clashing colors, or 2010-era density-for-its-own-sake. Not a gamified retail app: no confetti, no oversized dopamine green/red buttons, no meme-stock hype. Not a crypto neon dashboard: no purple/neon gradients, glowing cards, or "to the moon" styling.

## Design Principles

The numbers are the product. SP and CZ values, sector strength, and signal state must read precisely and instantly; never bury the calculation or dress it up so it's hard to trust.

Calm under live pressure. Screens used during market hours favor glanceability and speed over choreography or decoration — the tool disappears into the decision.

Approachable depth. Pack the capability, but keep defaults legible and the vocabulary plain enough that a trader newer to F&O stays oriented.

Never signal by color alone. Every directional cue (up/down, strong/weak, buy/sell) carries a second, non-color signal — icon, arrow, sign, or label — so it survives color blindness and low-contrast conditions.

Density where it's earned. Deep-analysis screens may run dense and detailed; live-scan screens stay sparse and scannable. Match the information load to the mode of the screen.

## Accessibility & Inclusion

Target WCAG 2.1 AA contrast across text and interactive states. Because the product leans on red/green for direction, color is never the sole carrier of meaning — pair it with icons, arrows, signs, or labels so color-blind users read the same information. Honor `prefers-reduced-motion` with non-animated alternatives.
