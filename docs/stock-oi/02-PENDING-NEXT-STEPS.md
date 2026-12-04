# Stock OI & Sectorial OI — Aage kya karna baaki hai (naye API accounts milne par)

Ye file batati hai ki 4 Dec 2026 ki discussion ke baad kaunsa kaam baad me karna hai. Jab naye Angel accounts ya Dhan account mile, tab yahan se process follow karna hai. Kya ho chuka hai, wo `01-FIXES-DONE.md` me hai.

---

## Final goal (user requirement)
**Har F&O stock (~210) ka total CALL OI aur total PUT OI har 1 minute save ho**, aur usse OI change calculate karke Stock OI aur Sector OI page pe dikhe.
- Strike-wise data dikhana zaroori nahi, sirf totals chahiye.
- Lekin total banane ke liye har strike ka OI fetch karna padta hai (~12,000 contracts), kyunki koi broker "total per stock" field nahi deta.

## Abhi ki situation (4 Dec ke fix ke baad)
| Cheez | Abhi |
|---|---|
| Page pe khula stock (max 5) | Full chain har 1 min ✅ |
| Baaki saare stocks + Sector page | Full chain har ~15 min (Angel throttle kare to slow) |
| Angel accounts | 2 (`primary-oi` → OI pool, `secondary-general` → general pool). Stock OI general pool use karta hai. |

---

## Option A — Naye Angel accounts (user plan: aaj raat 1, baad me 1-2 dost ke)

### Kitne accounts chahiye
| Goal | Zaroorat |
|---|---|
| Sweep har 15 min (abhi) | 1 general account kaafi, agar baaki load kam ho |
| Sweep har 5 min | ~3 calls/sec sustained → **~2-3 accounts** general pool me |
| Saare stocks har 1 min (REST) | ~240 calls/min = 14,400/hour → **~4-5 accounts sirf iske liye** + baaki app ke liye 1 |
| Saare stocks har 1 min (WebSocket) | 12,000 tokens ÷ 3,000 per account → **4 accounts** (+ abhi wala candle feed) |

⚠️ **Har account alag Angel client code (alag KYC) hona chahiye.** Ek account ki multiple API keys se limit nahi badhti. Dusron ke accounts use karna Angel ke terms me allowed hai ya nahi, ye Angel se confirm kar lena.

### Step 1 — Account add karna (code change nahi chahiye, 5 accounts tak)
4 Dec ke fix me general pool ab **5 accounts tak** support karta hai:

| Account | Env vars | Pool | Kaam |
|---|---|---|---|
| 1 | `ANGEL_API_KEY`, `ANGEL_CLIENT_ID`, `ANGEL_PASSWORD`, `ANGEL_TOTP_SECRET` | OI pool (`primary-oi`) + WebSocket feed | Index OI (3-min) |
| 2 | `ANGEL_*_2` | General (`secondary-general`) | Stock OI sweep + focus, candles, quotes |
| 3 | `ANGEL_API_KEY_3`, `ANGEL_CLIENT_ID_3`, `ANGEL_PASSWORD_3`, `ANGEL_TOTP_SECRET_3` | General (`extra-3`) | same |
| 4 | `ANGEL_*_4` | General (`extra-4`) | same |
| 5 | `ANGEL_*_5` | General (`extra-5`) | same |

**Naya account kaise add karein:**
1. Angel SmartAPI portal pe us account ki API key banao. TOTP enable karke uska secret lo.
2. Render dashboard → service `tradepalsar` → Environment me us number ke **chaaron** vars daalo. Ek bhi missing hua to account ignore hoga.
3. Save karo, service restart/deploy hogi.
4. Logs me check karo: `Angel-General` pool start pe accounts ki ginti aur naam (`secondary-general, extra-3`) dikhaata hai.

**Ye kaise madad karta hai:** pool "sticky failover" hai. Ek account throttle hua to 60 sec ke liye park hota hai aur agla account use hota hai. Har naya account Angel ka ek aur poora quote budget (5000/hour) jodta hai. Isliye sweep jaldi khatam hoga, aur sweep loop agla pass jaldi shuru kar dega.

⚠️ Ye abhi **parallel** nahi hai: ek waqt pe ek hi account use hota hai. Saare stocks har 1 min ke liye parallel use chahiye (Step 3).

### Step 2 — Settings badhao (sirf Render env vars, code nahi)
Accounts badhne ke baad Render dashboard → Environment me:

| Accounts (general pool) | `STOCK_OI_SWEEP_MINUTES` | `STOCK_OI_FOCUS_MAX` | `STOCK_OI_FOCUS_SYMBOLS` |
|---|---|---|---|
| 1 (abhi) | 15 | 5 | "" |
| 2 | 10 | 10 | top 10 stocks |
| 3 | 5 | 20 | top 20 stocks |
| 4-5 | 2-3 | 30 | — |

- Sweep code apne aap tez chalega: pass jaldi khatam hoga to agla jaldi shuru hoga.
- Log line `stock-OI sweep: … in Ns` se dekho ek pass kitne second leta hai. `STOCK_OI_SWEEP_MINUTES` ko us time se thoda zyada rakho.

### Step 3 — Har 1 minute ke liye code changes (4-5+ accounts hone par)
1. **Sweep ko accounts me parallel chalana.** Abhi pool "sticky" hai: ek account use karta hai, throttle pe dusre pe jaata hai. 1-min ke liye stocks ko accounts me baant ke parallel fetch karna padega (har account apna hissa). `AngelAccountPool` me ek "round-robin / per-account execute" API banana hoga.
2. **Per-endpoint throttle parking.** Abhi kisi bhi endpoint ka throttle (jaise `getOIData`, `getCandleData`) poore account ko 60 sec park kar deta hai, aur stock-OI quotes bhi ruk jaate hain. Angel limits per endpoint hain, isliye park bhi per endpoint hona chahiye. (`app/data/angel_pool.py` → `_park_and_advance`)
3. **Sweep ka timestamp:** 1-min pe har pass ek hi minute me khatam hona chahiye. Agar nahi hota to `bucket_of(now, 1)` alag minutes deta rahega, jo theek hai (forward-fill handle karta hai).
4. **Sector chart grid:** `SECTOR_OI_CHART_STEP_MINUTES` ko 1 kar do.
5. **Phase thresholds:** `PHASE_CONFIG` (`stock_oi_analytics.py`) 3-min interval ke liye tune tha (`pricePct 0.03`, `oiPct 0.1`). 1-min intervals pe moves chhote hote hain, isliye zyada intervals NEUTRAL aayenge. Real data dekh ke thresholds kam karne pad sakte hain.
6. **DB size:** 210 stocks × 375 min = ~79,000 rows/day, har row me per-strike JSON. Abhi ~25-50/stock/day hain. Neon free tier ki storage check karo. Agar bhari ho to per-strike JSON sirf har 15 min wale rows me rakho, 1-min rows me sirf totals (`call_oi`, `put_oi`).
   - ⚠️ Range build-up/unwinding per-strike math (`stock_oi_calc.strike_changes`) ko us case me 15-min rows se karna hoga.

### Option A2 — Angel WebSocket (REST ki jagah)
- Angel WS SnapQuote mode me `open_interest` deta hai. 3 connections × 1000 tokens per account.
- 12,000 contracts ke liye ~4 accounts (12 connections).
- Pehle CONTEXT/code me note hai: ~12k tokens ek subscribe frame me bhejne se 64 KB limit cross hui thi aur reconnect loop / OOM hua tha. Isliye **har connection max ~900 tokens**, chhote frames, aur alag process/instance (Render free 512 MB pe risky).
- Fayda: hourly quota ka tension nahi, data live. Nuksaan: zyada complexity, zyada memory.

---

## Option B — Dhan Data API (recommended long-term)

### Kyun
- Ek account me 5 WebSocket × 5000 = **25,000 instruments** → saare ~12,000 stock option contracts ek account me.
- Cost: ₹499 + GST/month, ya mahine me 25 F&O trades pe free.
- Angel pe load bahut kam ho jayega, baaki app ki throttling bhi kam hogi.

### Pehle verify karna (build se pehle, chhota test)
1. Dhan live feed ke **Quote/Full mode me derivatives ka OI aata hai ya nahi**. Mere knowledge ke hisaab se aata hai (alag OI packet), lekin docs page se confirm nahi ho paya.
2. Render free instance 12k instruments ke ticks handle kar pata hai ya nahi (CPU/memory). Na ho to Render Starter (~$7/month) lena padega.

### Implementation plan
1. **Credentials:** `DHAN_CLIENT_ID`, `DHAN_ACCESS_TOKEN`. Dhan token roz expire hota hai ya lambe time ka, ye check karo; refresh flow chahiye.
2. **Instrument mapping:** Dhan scrip master se har F&O stock ke nearest-expiry CE/PE contracts ke `security_id` nikalna. Angel ke `_ensure_stock_option_index` jaisa function `app/data/dhan_feed.py` me.
3. **Feed:** 5 WS connections, har ek ≤5000 instruments, 100 per subscribe message. Har tick pe memory me `oi[security_id] = value` update.
4. **Har minute snapshot:** naya background task, jo memory se har stock ka `call_oi`, `put_oi` aur per-strike map banaye aur **same `save_stock_option_oi(bucket, data)`** function se save kare. Data shape wahi rahe: `{call_oi, put_oi, call_val, put_val, strikes, expiry, spot, spot_prev, fut, fut_prev, expected, received}`.
   - Isse API, sector calc aur frontend me **koi change nahi** chahiye.
   - Coverage check (`complete_only`, 98%) yahan bhi lagao: jis contract ka tick abhi tak nahi aaya, uska stock save mat karo.
5. **Switch:** env `STOCK_OI_SOURCE=angel|dhan`.
   - Dhan pe: Angel ka sweep aur focus loop band (ya fallback), Dhan collector chalu.
   - `main.py` ke `if hasattr(source, "fetch_stock_option_oi"):` block ke paas ye choice daalna.
6. **Prev close baseline:** closing (15:30) snapshot se `save_stock_option_oi_baseline` (abhi wala closing pass logic reuse).
7. **Frontend:** `updateMode` me `focus: true, focusSeconds: 60` sab stocks ke liye bhejo → header "Updates every 1 min" dikhayega. Sector `emptyMsg` aur banner ke "~15 min" texts update karo.

---

## Chhote pending kaam (account se independent)
- [ ] **4 Dec ke baad verify:** Monday 09:15 ke baad Render logs me `stock-OI focus` (har minute) aur `stock-OI sweep` (pass time) dekhna. Agar pass > 15 min le raha hai, to Angel throttling abhi bhi zyada hai → Option A/B jaldi chahiye.
- [ ] **Prev close:** agar 4 Dec ka closing pass nahi chala, to Monday "first snapshot" baseline dikhayega. Monday ka closing pass chalne ke baad Tuesday se sahi hoga.
- [ ] **Stock search list:** frontend `FNO_STOCKS` me sirf 30 stocks hain, jabki backend ~210 track karta hai. Saare F&O stocks search me laane ke liye backend se list lo (jaise `/api/sectorial-oi/mapping`).
- [ ] **Index OI (dusra page) bhi same general/OI pool use karta hai.** `prev_day_oi` NFO indices ke liye abhi bhi ~2 calls per strike karta hai (pre-open me). Stored close available ho to ye skip hota hai. Ye theek chal raha hai, sirf dhyan rakhna.
- [ ] **Angel account split:** abhi `primary-oi` sirf index OI ke liye hai, aur stock OI + baaki sab `secondary-general` pe. Logs me general pool zyada throttle hota dikha. Naya account aaye to general pool me daalna.
- [ ] **Full test suite:** `cd apps/backend && .venv/bin/python -m pytest tests -q` local pe chalana. Sandbox me packages install nahi ho sake, isliye sirf pure tests chale.

## Quick reference — kahan kya hai
| Kaam | File |
|---|---|
| Collector loops (sweep, focus, closing) | `apps/backend/app/main.py` (search `refresh_stock_option_oi`, `refresh_focus_stock_oi`) |
| Angel fetch (chunked) | `apps/backend/app/data/angel_one.py` → `fetch_stock_option_oi` |
| Account pool / throttle | `apps/backend/app/data/angel_pool.py` |
| Focus registry | `apps/backend/app/services/stock_oi_focus.py` |
| Settings / env vars | `apps/backend/app/core/config.py`, `render.yaml` |
| Stock API | `apps/backend/app/api/routes/stock_oi_analytics.py` |
| Sector API + math | `apps/backend/app/api/routes/sectorial_oi.py`, `app/engine/sector_oi_calc.py` |
| Frontend | `apps/frontend/src/components/oianalytics/StockOIComponent.jsx`, `SectorialOIComponent.jsx` |
