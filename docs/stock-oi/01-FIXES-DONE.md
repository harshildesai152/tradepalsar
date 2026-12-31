# Stock OI & Sectorial OI page — Kya fix kiya (4 Dec 2026)

Page: `https://tradepalsar-theta.vercel.app/oianalytics/stock-oi`
PR: https://github.com/harshildesai152/tradepalsar/pull/8 (branch `fix/stock-oi-two-tier-collector`)

Ye file poori discussion ko top se bottom tak cover karti hai: problem kya thi, root cause kya nikla, kya decide hua, aur code me kya change hua.

---

## 1. Problem jo report hua tha (3 screenshots)

1. **Sector OI (Image 1):** timeline 9:15 se aage nahi badh rahi thi. "No sector matches this scenario" dikh raha tha, aur saare KPI 0 / None the.
2. **Stock OI (Image 2):** RELIANCE ke saare numbers 0.0% the, "Data as of 09:15" aur "Changes vs today's first snapshot (prev close n/a)" dikh raha tha. Bar chart me zero line upar chipki thi aur neeche bada khaali grey area tha (UI alignment kharab lag raha tha).
3. **Intraday OI Movement (Image 3):** graph me sirf ek flat line thi, koi movement nahi.

## 2. Root cause (Render logs + code se confirm kiya)

**Teeno problems ki ek hi wajah thi: database me aaj ka sirf 1 snapshot save hua tha.**

- 3 Dec raat ke commit `f504053` ne stock-OI collector ko ATM ±5 strikes se **poore option chain** par switch kar diya:
  - ~210 stocks, ~12,000 option contracts
  - ~240 `getMarketData` calls har pass
- Ye pass **har 3 minute** chalne ke liye set tha, yaani ~4,800+ calls/hour.
- Angel ki Market Quote limit **10/sec, 500/min aur 5000/hour per account** hai. Baaki app (candles, index OI, prices) bhi isi account pe chalta hai.
- Natija:
  - Angel account har ~60 sec me throttle ho raha tha ("All Angel accounts rate-limited; waiting 60s").
  - Throttled batch ke stocks drop ho jaate the.
  - Aaj ka pehla pass **7637 sec (~2 ghante)** me pura hua.
  - 11:47 ke deploy ne chal raha pass bhi khatam kar diya, aur uske baad ek bhi pass complete nahi hua.
- **Galat timestamp:** wo ek snapshot "09:15" label ke saath save hua, jabki data 09:15–11:22 ke beech fetch hua tha (label pass ke start time ka lagta tha).
- **Faltu calls:** ek background job (index prev-day OI) SENSEX (BFO) ke har contract ke liye `getOIData` call kar raha tha. Ye call hamesha `AB1012 Bad Request` deti hai, aur har expiry pe ~300 calls same account ke budget se jaa rahi thi.
- **"prev close n/a":** purane ATM±5 rows startup pe delete ho gaye the, aur full-chain wala kal ka closing baseline exist hi nahi karta tha.
- Sector page bhi wahi `stock_option_oi` table padhta hai. Ek snapshot → change 0 → koi sector match nahi.

## 3. Discussion me kya decide hua

| Sawal | Jawab / decision |
|---|---|
| Saare stocks ka total CALL & PUT OI har 1 minute? | **Angel ke 1-2 accounts se possible nahi.** Angel "total OI per stock" nahi deta; total = har strike ka OI jodna. Isliye sirf total store karne pe bhi har minute ~12,000 contracts fetch karne padenge (~240 calls/min = ~14,400/hour, limit 5000/hour). WebSocket pe bhi limit 3 connections × 1000 = 3000 tokens per account hai. |
| Angel ki PCR API? | Ek call me saare stocks ka sirf **ratio** deti hai, CALL/PUT totals nahi. Kaam ki nahi. |
| Multiple Angel accounts? | Haan, limit per account (client code) hai. Full chain har minute ke liye ~5-7 alag Angel accounts chahiye (har ek alag KYC / client code). |
| Dusre broker? | **Dhan sabse best:** 5 WebSocket × 5000 = 25,000 instruments ek account me, ₹499+GST/month (ya 25 F&O trades/month pe free). Zerodha (9,000/app, ₹500/app), Upstox (~2000-3000), Fyers (free me 100) fit nahi hote. |
| Abhi kya karna hai? | Dhan account abhi nahi hai, isliye **abhi Angel ke saath best possible setup** banana hai. Code aisa ho ki naye accounts add karne pe data automatically better ho. |

## 4. Kya change kiya (code)

### 4.1 Backend — Two-tier collector (`apps/backend/app/main.py`)
Purana single "har 3 min full chain" loop hata ke do loops banaye:

- **SWEEP tier (saare stocks):**
  - Har stock ka full chain, naya pass max har **15 min** (`STOCK_OI_SWEEP_MINUTES`).
  - Agar pass slow hai to agla pass turant shuru hota hai. Isliye Angel accounts badhne pe pass fast hoga aur data apne aap fresh hoga, code change nahi chahiye.
  - Har **20 stocks** complete hone pe save (`STOCK_OI_SAVE_CHUNK`). Pass chalte-chalte page bharta jaata hai, aur restart pe max ek chunk ka loss hota hai.
- **FOCUS tier (page pe khula stock):**
  - Jo stock Stock OI page pe khula hai, uska full chain **har 60 sec** (~3 calls) (`STOCK_OI_FOCUS_INTERVAL_SECONDS`).
  - Max **5 stocks** ek saath (`STOCK_OI_FOCUS_MAX`). Last request ke 10 min tak stock focus me rehta hai.
  - `STOCK_OI_FOCUS_SYMBOLS` se ek fixed watchlist hamesha 1-min pe track ho sakti hai (default khaali).
- **Sahi timestamp:** har row pe wahi IST minute lagta hai jab uska data asal me aaya.
- **Closing pass:** 15:30–16:30 ke beech ek full pass chalta hai:
  - Asli closing OI 15:30 label ke saath save karta hai.
  - Usi waqt next day ka per-strike baseline likh deta hai, taaki "vs previous close" sahi rahe.
- **Throttle pe retry:** throttled batch ab wait karke retry hota hai (`retry_on_rate_limit=True`), stock drop nahi hota.

### 4.2 Backend — Angel fetch (`apps/backend/app/data/angel_one.py`)
- `fetch_stock_option_oi()` me naye options:
  - `symbols` (sirf kuch stocks)
  - `on_chunk` (chunk-wise save)
  - `chunk_size`
  - `retry_on_rate_limit`
- Spot/futures prices ab sirf unhi stocks ke liye laaye jaate hain jo save ho rahe hain (`_spot_and_futures_quotes(symbols)`).
- `prev_day_oi()`: BFO (SENSEX) ke pehle 5 contracts sab `AB1012` dein to us din ke liye ruk jaata hai. Har expiry ki ~300 faltu calls band.

### 4.3 Backend — Baseline guard (`apps/backend/app/db/repository.py`)
- `load_stock_option_oi_close()` ab sirf 15:00 ke baad wale row ko "close" maanta hai.
- Aaj jaisa din (last row ~11:22) next day ka galat baseline nahi banayega. Baseline na ho to API "first snapshot" pe fallback karti hai aur label dikhati hai.

### 4.4 Backend — API (`stock_oi_analytics.py`, `sectorial_oi.py`, `sector_oi_calc.py`)
- `/api/stock-oi` aur `/api/stock-series` stock ko focus me register karte hain (sirf aaj ki date pe).
- Response me naye fields:
  - `updateMode` = `{focus, focusSeconds, sweepMinutes}`
  - `snapshots` = kitne rows hain
  - `bucketMinutes` = stock ki asli row spacing (median)
- Sector intraday chart: har stock **forward-fill** hota hai 5-min grid pe (`SECTOR_OI_CHART_STEP_MINUTES`). Stocks ab alag minutes pe aate hain, isliye purana "same bucket" logic gaps dikhata. Last point hamesha newest row hota hai.
- Naya module `app/services/stock_oi_focus.py`: focus registry.

### 4.5 Config (`config.py`, `render.yaml`)
**Extra Angel accounts:** general pool ab 5 accounts tak le sakta hai (`ANGEL_*_3`, `_4`, `_5`; chaaron fields zaroori). Pehle har pool me exactly 1 account fix tha, isliye naya account add karne se koi fayda nahi hota. Ab naya account Render env me daalte hi stock-OI sweep ko extra quote budget milta hai (details file 02 me).

Naye env vars (defaults code me hain, Render pe set karne ki zaroorat nahi):

| Env var | Default | Matlab |
|---|---|---|
| `STOCK_OI_SWEEP_MINUTES` | 15 | Saare stocks ka full-chain pass max kitni der me |
| `STOCK_OI_FOCUS_INTERVAL_SECONDS` | 60 | Khule stock ka refresh |
| `STOCK_OI_FOCUS_MAX` | 5 | Ek cycle me max focus stocks |
| `STOCK_OI_FOCUS_TTL_SECONDS` | 600 | Page band hone ke baad kitni der focus rahe |
| `STOCK_OI_FOCUS_SYMBOLS` | "" | Hamesha 1-min wali watchlist |
| `STOCK_OI_SAVE_CHUNK` | 20 | Sweep me kitne stocks pe save |
| `SECTOR_OI_CHART_STEP_MINUTES` | 5 | Sector intraday chart ka grid |

`STOCK_OI_BUCKET_MINUTES` ab collector use nahi karta (purana env var rehne do, koi nuksaan nahi).

### 4.6 Frontend
**`StockOIComponent.jsx`:**
- 1-minute grid. Line sirf asli feed gap (> 35 min) pe tootti hai, 1-min aur 15-min data mix ho tab bhi.
- Header: status right side pe stack hota hai (alignment fix). "Updates every 1 min" ya "~15 min" dikhta hai.
- Saaf messages, 0 / None ki jagah:
  - "Only one OI snapshot is stored so far…"
  - "Latest OI snapshot is from HH:MM (N min ago)… feed is behind"
  - Intraday chart: "needs at least two snapshots"
- Zero-change bar chart: zero line beech me, upar "No PUT/CALL OI change in this range yet" (grey khaali area wala alignment issue fix).
- Pehli load pe hardcoded purani expiries (2026-10-31, 2026-11-28) hata di.

**`SectorialOIComponent.jsx`:**
- 1-minute grid, har minute refresh.
- Empty chart ka sahi reason dikhata hai: "abhi data nahi", "abhi change nahi (next sweep ~15 min)", ya "koi sector match nahi".
- Data 35 min se purana ho to banner dikhata hai.

## 5. Testing
- ✅ Pure Python tests pass:
  - `test_sectorial_oi_range` (forward-fill ke hisaab se update + naya test)
  - `test_stock_oi_calc`
  - naya `test_stock_oi_focus`
- ✅ Stub harness se `fetch_stock_option_oi` check kiya:
  - chunk-wise emit
  - sirf ek stock fetch karne pe sirf 1 OI call
  - fail hua batch sirf apne stocks drop karta hai
- ✅ Saari edited Python files compile hoti hain. JSX esbuild se parse hota hai, eslint `no-undef` me 0 errors.
- ⚠️ Poora `pytest` suite aur `next build` yahan nahi chal paye, kyunki sandbox me packages install nahi ho sakte (network band). Merge ke baad Render/Vercel build hi asli check hai.

## 6. Deploy aur verify kaise karein
1. PR #8 merge karo → Render (backend) aur Vercel (frontend) auto-deploy honge.
2. Render logs me ye lines dikhni chahiye:
   - `stock-OI focus RELIANCE: 1/1 saved` — page khula ho tab har minute
   - `stock-OI sweep: N symbols complete, N rows saved in Ns` — har pass ke baad
   - closing ke baad `stock-OI sweep (closing)` aur `saved N closing baselines for tomorrow`
3. Page pe:
   - Stock OI ka "Data as of" har minute badhna chahiye.
   - Timeline aage badhni chahiye.
   - Sector chart ~15-30 min me bharna chahiye.

## 7. Deploy ke baad mila issue: Render crash loop (PR #9)
- **Kya hua:** PR #8 deploy hone (15:34) ke baad backend har ~90 sec me restart ho raha tha. Render events me `HTTP health check failed (timed out after 5 seconds)` aa raha tha.
- **Wajah (pehle se maujood bug):**
  - Restart pe backend poore din ke 62,908 candles replay karta hai, phir SP/CZ/MPI/DMPE recompute karta hai.
  - Ye sab event loop pe synchronous chalta tha. Render free plan (0.15 CPU) pe isme 40+ sec lagte the.
  - Is beech health check fail hota, Render restart karta, aur agle start pe phir wahi hota. Ye loop poore weekend chalta.
  - Yahi pattern 08:48–09:05 pe purane code pe bhi tha.
- **Fix:** replay aur recompute ab `asyncio.to_thread` me chalte hain, taaki health check aur APIs jawab dete rahein.
- **Note:** Render free plan pe memory ~385 MB / 512 MB rehti hai. Aaj subah 08:46 pe ek OOM kill bhi hua tha. Load badha to Starter plan lena pad sakta hai.

## 8. Abhi bhi limitation (detail file 02 me)
- Sector data har ~15 min (ya slower, jab Angel throttle kare). Har minute nahi.
- 1-min data sirf khule stock (max 5) ka. Kisi stock ki 1-min history tabhi se shuru hoti hai jab wo pehli baar khola gaya.
- Agar 4 Dec ka closing pass nahi chala (PR 16:30 ke baad merge hua), to Monday ke changes "today's first snapshot" se dikhेंगे, label ke saath.

---

## 9. 29 Dec 2026 — Page rebuild (dark theme, timeline, expiry ke baad ka data)

**Problem:** dark theme me poora page bigda hua tha (text gayab, slider gayab, white boxes), upar ki timeline ek baar peeche karne ke baad aage nahi jaati thi, aur "kaafi stocks ka data nahi aa raha".

| Problem | Asli wajah | Fix |
|---|---|---|
| Timeline 10:50 pe atak gayi, "280 min ago" warning | Slider ki aakhri limit `asOf` se aati thi, aur `asOf` chuni hui range ke saath peeche chala jaata tha | `/api/sectorial-oi` ab `latestAt` (din ka sabse naya snapshot) bhejta hai; slider aur warning usi se chalte hain |
| Dark me slider / text / numbers gayab | Colours component me hardcoded the; `globals.css` ka `.dark input` slider ke upar card colour paint karta tha | Saare colours `stockOi.css` ke tokens se (light + dark ek jagah). `globals.css` se is page ke purane override hata diye |
| Expiry ke agle din har stock ka "prev close n/a" | Closing pass expire ho chuki chain save karta tha, aur NSE bhavcopy Render ko 403 deta hai | `app/services/stock_oi_rollover.py`: session ke baad agli expiry ki closing OI Angel se padh ke baseline me save |
| Expiry ke agle subah purane contracts chune jaa sakte the | `_ensure_stock_option_index` expired contracts bhi "nearest" maanta tha | Sirf aaj ya aage ki expiry |
| Chhoti range (jaise 10:01–10:04) khaali dikhti thi | 5-min sweep ke beech koi row nahi hoti | 35 min tak purani aakhri reading use hoti hai (`range_rows`), change 0 |

**Frontend files:** `oiSession.js` (time range logic), `OiControls.jsx` (timeline, expiry, date), `OiCards.jsx` (cards + charts, sector aur stock dono ke liye ek hi), `stockOi.css`, aur dono purane components. Test/dummy data generator code hata diya.

**Log lines:** `stock-OI: closing OI of <date> stored for N of M stocks that had none for their next expiry`

---

## 10. 30 Dec 2026 — Net Position & Distribution cards ka naya design

Sirf dikhne ka badlav; calculation, API aur data wahi hai.

- **Bars:** Build-up = solid bright, Unwinding = outline wala khaali bar, Net = solid gehra. Value 0 ho to bar nahi banta.
- **PCR:** donut ke neeche se hata kar apne card me, bade number ke saath. Line ka beech = 1 (PUT OI = CALL OI), scale 0 se 2.
- **Total Bulls / Bears ka % badge:** PUT hamesha green, CALL hamesha red. Badha ya ghata arrow aur + / − se pata chalta hai (pehle colour market ke asar se aata tha).
- **Files:** `OiCards.jsx`, `stockOi.css`, `StockOIComponent.jsx`. Sector analytics ke cards bhi yahi use karte hain.

---

## 11. 30 Dec 2026 — Timeline: date aur Window hataye, wapas Live aane ka button

- **Trading date box** hata diya (Sectorial OI aur Stock OI dono). `stock_option_oi` me sirf aakhri trading day rehta hai (`cleanup_stock_option_oi`), isliye purani date par data hota hi nahi tha. Page `latestTradingDate` + `useFollowSession` se khud sahi din dikhata hai.
- **Window (range ki lambai)** aur alag "Go to latest" button hata diye.
- **Full Day** ab wapas aane ka button bhi hai: end ko peeche karte hi green ho jaata hai, market khula ho to "Live · Full Day". Current time par end box me "Live".
- Stock OI ki status line me "Live" ab sirf current time par aata hai; pehle purane time par bhi aata tha.

---

## 12. 30 Dec 2026 — Sectorial OI chart ke neeche wali line

- Data 6 barabar column me: Previous day, Current, Net change, Sector price, Bias, Stocks. Left me sector ka naam aur %. Height aur jagah fix hai, isliye bar badalne par kuch hilta nahi; value na ho to "–".
- "Point at a bar..." wala text hata diya. Line hamesha bhari rehti hai: pehle mouse wale bar ka data, warna neeche khule sector ka, warna top rank wale sector ka (`topItem`, wahi sector jo upar "Largest ... OI rise" tile me hai).
- **Files:** `SectorialOIComponent.jsx`, `stockOi.css`. API aur calculation wahi hai.

---

## 13. 30 Dec 2026 — Stock OI Overview dobara banaya, aur stock F&O ka close 15:45

- **Phase:** pehle har 1 minute par nikalta tha, isliye din ka ~94% "Neutral" aata tha. Ab har 15 minute ke block par nikalta hai (`app/engine/stock_oi_phase.py`), rule wahi hai. RELIANCE 30 Dec: Neutral 94% → 36%. Calculation frontend se hata kar backend me; `/api/stock-series` ab `phases`, `phaseTotals`, `phaseRule` bhejta hai. Block ki lambai sab stocks ke liye ek hai, chahe stock har 1 minute padha jaye ya har 5.
- **Close 15:30 → 15:45:** 7 Dec 2026 se NSE par stock futures/options 15:45 tak chalte hain. Pehle 15:30 ke baad ki readings bhi "15:30" ke naam se us reading ke upar likhi jaati thi. Ab `CLOSE_MINUTE` (`stock_oi_ingest.py`) aur `CLOSE_MIN` (`oiSession.js`) 15:45 hain; closing pass 16:00 se, `stock_oi_rollover.SETTLED` 16:05. Ye poore Stock OI page (dono timelines) par lagta hai. Index OI aur baaki pages abhi 15:40 par hain (`core/timeframes.MARKET_CLOSE`).
- **UI (`OiOverview.jsx`):** upar 5 cards (stock price, futures, sector, PUT OI, CALL OI): latest value aur change %. Previous close ki value cards me nahi likhi jaati; change % usi se nikalta hai (heading me likha hai). Do alag chart, user ki bheji image ke style me: "Price through the day" aur "OI through the day"; plain background (grid nahi, sirf 0% ki line), saaf lines, latest reading par dot aur dotted line, naam title ke saamne right me (click se line chhupti hai). Dono chart upar-neeche poori width me hain aur height window ke hisaab se set hoti hai (`chartHeight`), taaki dono ek screen me dikhen; badi window me cards bhi. Lines har 3 minute ki asli reading se banti hain (`STEP_MIN`; pehle ek ghante me har minute), latest reading hamesha hoti hai; koi average nahi. Neeche har phase ka kul samay; kisi minute ka phase OI chart ke tooltip me. Tooltip do hain aur saath khulte hain, cursor kisi bhi chart par ho: Price chart par stock, futures aur sector; OI chart par phase, PUT OI aur CALL OI. Dono ka time aur jagah ek hai. Phone par har tooltip apne chart ke neeche, ek line = ek column. Arrow aur rang cards jaise. Jis minute me price nahi hota wahan 20 minute tak ka last price dikhta hai, uske time ke saath. Day phase card, cards ke chhote chart aur phase ki patti user ke kehne par hataye.
- **Sector:** chune hue stock ke sector ka change % ek card me (sirf sector ka naam aur change %) aur Price chart me line. Rule wahi jo Sector Scope aur Sector Flux ka hai: sector ke F&O stocks ke change ka seedha average, previous close se. Har minute ki value `app/engine/sector_day.py` nikalta hai, data `app/services/sector_change.py` laata hai (`candle_1m` + RAM ki candles; ek sector ka jawab 20 second tak dobara use hota hai). `/api/stock-series` me naya: `sector` aur har point ka `sectorChg`. Session ke baad din ki aakhri reading exchange ke official close se hoti hai (`day_close`), jaise Sector Scope par. Stock ka apna price bhi (`_at_official_close`, sirf API ke jawab me; DB ki row wahi rehti hai). Sector ka data na mile to card aur line nahi dikhte, baaki page waise hi chalta hai. Sectorial OI ki "Sector price" alag hisaab hai (OI ke hisaab se weighted), isliye dono number thode alag ho sakte hain.

## 31 Dec 2026: graph me subah ka ya beech ka data gayab

- **Wajah:** har stock ke option contracts ki list server start hone par ek baar banti thi. Server 30 Dec ki raat se chal raha tha, exchange ne raat me strikes badal diye, aur 31 Dec ko 224 me se 186 stocks har round me "incomplete" hokar save nahi hue. Sector ka graph sirf bache hue stocks se ban raha tha.
- **Fix:** list roz ki nayi contract file se dobara banti hai (`_ensure_stock_option_index`). Kisi round me 5 se zyada stocks adhoore hon aur koi request fail na hui ho, to file turant dobara padhi jati hai (30 minute me ek baar). Log me un contracts ke naam aate hain jinka quote nahi mila.
- **Chhoote minutes** (`stock_oi_backfill`): har 5 minute me server khud dekhta hai ki kis stock me 15 minute ya zyada ka gap hai (`schedule_day`, `main.fill_stock_oi_gaps`) aur use exchange ki OI history se bharta hai; kisi ko stock kholna nahi padta. Fail ho to 10 minute baad phir koshish.
  - **Do alag lane:** page par khula stock turant aur sabse pehle bharta hai (har minute); baaki sab 5-minute grid par background me, Stock OI ke budget share ke andar. Khula hua sector line me sabse aage aata hai.
  - **Tez kyun:** khule stock ke 8 contracts ek saath maange jaate hain (background me 2: 8 se live round 2 guna dheema ho raha tha), aur jin me aaj koi trade nahi hua unki call nahi hoti (`_stk_opt_idle`); unka OI din bhar wahi hai jo abhi ki reading me hai. Pehle ek-ek contract aata tha aur har stock price ki candle ke liye ruk jaata tha, jise Angel throttle kar raha tha: 38 minute me 9 stocks, AUBANK 10 minute me.
  - **Aakhri trade ke baad ka OI** live reading se: history us minute ka OI trade ginne se pehle ka deti hai, isliye kam trade wale stocks 1% check me atak jaate the. Kachchi history bhi live se 20% ke andar honi chahiye (galat unit pakadne ke liye). Match na ho to log me contracts ke naam aate hain.
  - **Price** ab hamare apne table se aata hai (`load_minute_prices`: share `candle_1m`, futures `oi_5m`). Na mile to khali rehta hai; OI uske liye nahi rukta.
- **Previous close me chhoote strikes** (`stock_oi_rollover.complete_close_strikes`): exchange din ke beech naye strikes jodta hai jo us din ki contract file me nahi hote, isliye 16:00 ke closing round me bhi nahi aate (NSE ki bhavcopy hamare server ko 403 deti hai). Agle din unka poora OI "build-up" dikhta tha: CUPID 9:15 par hi PUT OI +122%, aur FMCG sabse upar. Ab ye strikes previous close me jud jaate hain: us contract me aaj trade nahi hua to abhi ka OI, warna aaj ki history ki pehli reading.
- **9:15 ka point:** din previous close ke OI se khulta hai, isliye pehli reading 9:30 tak aa jaye to graph 9:15 par 0% se shuru hota hai. Usse der ho to gap hi dikhta hai.
