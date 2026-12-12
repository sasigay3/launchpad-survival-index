# Superteam Earn Submission — Launchpad Survival Index

**Hackathon:** CoinGecko "Long Tail" (Superteam Earn)
**Track:** Analytics, Data & Media
**Submission deadline:** 2026-12-15 23:59 UTC

> Draft answers for the Superteam Earn submission form. Replace the three
> placeholder links before submitting.

---

## Project name

Launchpad Survival Index

## One-line summary

A dashboard that measures how many newly launched Solana tokens still have real liquidity after 1, 3, 7 and 30 days — broken down by launchpad, with a true forward-tracked cohort instead of survivorship-biased snapshots.

## Description

Thousands of tokens launch on Solana every day through pump.fun, LetsBONK, Raydium LaunchLab, Meteora DBC, Moonshot, Moonit and others. Almost all of them die — but nobody publishes how fast, or whether the launchpad you choose changes your odds. The Launchpad Survival Index answers that question with CoinGecko on-chain data.

A pool counts as **alive** if it holds ≥ $10,000 in reserve (liquidity) and is still trading. The dashboard shows:

- **Headline survival by pool age** (<24h · 1–7d · 7–30d · 30d+). In our 2026-12-12 sample of 723 unique Solana pools, only **7.0% of pools under 24h old** were alive, vs 24.1% at 1–7 days, 59.0% at 7–30 days and 66.7% at 30d+.
- **Survival by launchpad**, with liquidity-threshold shares ($1k / $10k / $50k) and medians. Launch venues differ dramatically from established DEXes in the same sample: LetsBONK 3.3% alive, Raydium LaunchLab 1.7%, Moonit 0.0%, Moonshot 6.7% — versus Raydium 71.7%, Meteora 76.3% and Orca 100%.
- **A launchpad × age matrix** and the biggest surviving pools.
- **True cohort survival (tracked since 2026-12-05):** every daily run registers pools first seen at ≤ 2 days old into that day's launch cohort (1,141 cohort pools across 8 cohort days as of 2026-12-12) and re-checks them on later runs, so survival at 0/1/3/7/14/30 days is *measured on a fixed set of launches* — no survivor can enter a cohort late. Measured pooled survival: **day-0 8.0% → day-1 3.8% → day-3 1.7% → day-7 1.0%** (the 2026-12-05 cohort, 490 pools checked at day 7, 5 still alive). This fixes the survivorship bias that affects the cross-sectional view, and the dashboard labels the two measurements honestly: cross-section = upper bound, cohort = measured.

The pipeline is a single dependency-free Python script; the dashboard is one static HTML file with no build step, so any judge can run it end to end from the README.

## How CoinGecko API is used

All pool and token data comes from **GeckoTerminal, CoinGecko's on-chain data product**, via its free public API (`https://api.geckoterminal.com/api/v2`):

- `GET /networks/solana/new_pools` — near-census of the newest launches
- `GET /networks/solana/trending_pools` — pools the market is trading now
- `GET /networks/solana/dexes/{dex}/pools` — per-launchpad samples (pump-fun, pumpswap, letsbonk-fun, raydium-launchlab, meteora-dbc, moonshot, moonit, boop-fun, raydium, meteora)
- `GET /networks/solana/pools/multi/{addresses}` — batched cohort re-checks (30 pool addresses per call)

Each pool record provides creation time, reserve (liquidity) in USD, 24h volume and transactions, FDV, DEX and base-token mint. The pipeline dedupes pools across sources, classifies each by launchpad of origin, computes age, aggregates survival statistics into `data.json` for the dashboard, persists each day's raw sample to `snapshots/`, and maintains the cohort registry (`cohort.json`). The classic CoinGecko API is used for one context number — the SOL/USD price in the header — and an optional `COINGECKO_API_KEY` (e.g. the complimentary Analyst key for hackathon builders) is supported via `.env`.

## How Solana is used

- The entire dataset is **Solana on-chain state**: live Solana DEX pools, token mints, reserves and trades indexed by GeckoTerminal.
- Launchpad attribution uses the Solana mint addresses themselves: pump.fun mints end in `pump`, LetsBONK mints end in `bonk` — a token keeps its origin even after graduating to PumpSwap, Raydium or Meteora, so the classifier checks the mint suffix before falling back to the pool's DEX.
- It is read-only analytics over Solana: no wallet, signing or transactions are needed to use it.

## What was built during the hackathon window (from 2026-12-01)

Everything in this repository was built from scratch during the hackathon window (project work began 2026-12-05):

- `pipeline.py` — dependency-free data pipeline: three-way sampling (new pools, trending pools, per-DEX pools), launchpad classification, survival aggregation, daily snapshot store, cohort registry and batched cohort re-checks.
- `index.html` — the static dashboard: age-bucket cards, true-cohort section, per-launchpad bars and threshold table, launchpad × age matrix, biggest survivors, and an explicit methodology/bias section.
- Daily snapshot + cohort infrastructure, run every day since 2026-12-05, so the launch cohorts have measured 1/3/7-day checkpoints before the submission deadline (day-7: 1.0% of the 2026-12-05 cohort still alive).
- README with setup steps, API/Solana usage, and an honest methodology & limitations section.

No pre-existing project was extended; there is no "built before 1 Dec" component to declare.

## Links

- **Live demo:** https://sasigay3.github.io/launchpad-survival-index/
- **Public GitHub repo:** https://github.com/sasigay3/launchpad-survival-index
- **Demo video (≤ 3 min):** <TODO: paste demo video URL — see DEMO_VIDEO.md for the recording plan>

## Screenshots

- `screenshot-v2.png` — current dashboard: age buckets, true-cohort survival, per-launchpad survival
- `screenshot-v1.png` — v1 cross-sectional dashboard
- **Builder X (Twitter):** https://x.com/p18068482 (@p18068482)
