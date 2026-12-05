# Demo Video Plan — Launchpad Survival Index

**Length:** ≤ 3:00 · **Format:** screen recording of the real dashboard (serve
locally with `python3 -m http.server 8000` or the live demo URL) + a short
terminal shot of the pipeline. Numbers below are from the 2026-12-05 run
(680 unique pools); re-check the on-screen numbers on recording day and adjust
the script figures to match what is visible.

## Storyboard

| Time | On screen | What happens |
|---|---|---|
| 0:00–0:20 | Dashboard hero, scrolled to top: title "Launchpad Survival Index" and the snapshot line | Title card / opening frame. Camera rests on the question in the subtitle. |
| 0:20–0:50 | The four "Still alive, by pool age" cards | Slow zoom/pan across the cards: 4.5% (<24h) → 23.5% (1–7d) → 50.0% (7–30d) → 73.7% (30d+). Cursor pauses on the 4.5% card. |
| 0:50–1:25 | "True cohort survival" section | Show the cohort cards (day 0: 6.3%, 27 of 428 pools) and the cohort table; highlight the "tracked since 2026-12-05" note and the empty later checkpoints filling in as cohorts age. |
| 1:25–2:00 | "Survival by launchpad" bars + table | Scroll the bars: pump.fun vs LetsBONK 3.3%, Meteora DBC 3.3%, Moonit 0.0% — then contrast with Raydium 74.1% and Orca 93.3% in the table. |
| 2:00–2:30 | Terminal window | Run `python3 pipeline.py` (sped up 4–8×) showing it sampling new/trending/per-DEX pools and writing `data.json`, `snapshots/<today>.json` and `cohort.json`; refresh the dashboard to show the new snapshot timestamp. |
| 2:30–3:00 | Methodology section of the dashboard, then back to the hero | Scroll the methodology/bias note (cross-section = upper bound, cohort = measured), end on the dashboard title + repo/demo links on screen. |

## Narration script (English, ready to record)

**0:00–0:20**
"Thousands of tokens launch on Solana every day. Almost all of them die. This is the Launchpad Survival Index — we measure how fast they die, and whether the launchpad you launch on changes your odds."

**0:20–0:50**
"We sampled 680 live Solana pools from CoinGecko's on-chain data. A pool counts as alive if it still holds at least ten thousand dollars of liquidity and is still trading. Of pools less than a day old, only four and a half percent are alive. At one to seven days it's twenty-three percent, and even at a month, a quarter are gone."

**0:50–1:25**
"But snapshots like that have a flaw: they over-sample survivors. So since December 5th we also track launches forward. Every pool we first see young joins that day's cohort — 428 pools in the first one — and gets re-checked every day. Only six point three percent were alive on day zero, and because nobody can join a cohort late, the day-one, day-three and day-seven numbers that are now filling in are measured, not estimated."

**1:25–2:00**
"And the launchpad matters. In the same sample, LetsBONK and Meteora DBC pools sit at about three percent alive, Moonit at zero — while established venues like Raydium and Orca are above seventy and ninety percent. Where a token is born is one of the strongest signals for whether it survives."

**2:00–2:30**
"Everything is one dependency-free Python pipeline. It pulls new pools, trending pools and per-launchpad samples from the GeckoTerminal API, classifies each token by its mint address — pump dot fun tokens end in 'pump', LetsBONK in 'bonk' — saves a daily snapshot, updates the cohort registry, and renders this static dashboard. No build step."

**2:30–3:00**
"We label our own bias on the page itself: the cross-section is an upper bound, the cohort is the measurement. The code, the data and the daily snapshots are all in the repo. Launchpad Survival Index — built on CoinGecko data, for the Long Tail hackathon. Thank you."

## Recording notes

- Record at 1080p, browser zoom ~110% so table text is legible.
- Use the freshest pipeline run so the snapshot date and cohort checkpoints are current; if the day-7 checkpoint (2026-12-12) has landed by recording day, call it out in segment 3.
- Keep total runtime under 3:00 — the script above is ~430 words (≈2:50 at a calm pace).
