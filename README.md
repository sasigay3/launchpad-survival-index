# Launchpad Survival Index

**Of the tokens launched on Solana launchpads, how many still have real liquidity after 7 and 30 days — broken down by launchpad?**

Thousands of tokens launch on Solana every day via pump.fun, LetsBONK, Raydium LaunchLab, Meteora DBC, Moonshot and others. Almost all of them die. This dashboard measures how fast, and whether the launchpad you launch on changes your odds.

A pool counts as **alive** if, at snapshot time, it holds **≥ $10,000 in reserve (liquidity)** and **traded in the last 24 hours**.

Built for the CoinGecko **"Long Tail"** hackathon on Superteam Earn — *Analytics, Data & Media* track.

## What it shows

- Headline alive-rate by pool age: **<24h · 1–7d · 7–30d · 30d+** (cross-sectional snapshot)
- **True cohort survival (tracked since 2026-12-05):** pools registered at launch and re-checked daily — survival at 0/1/3/7/14/30 days after first sight, pooled and per cohort day, with cohort sizes
- Survival by launchpad (pump.fun, PumpSwap, LetsBONK, Raydium LaunchLab, Meteora DBC, Moonshot, Moonit, …) with liquidity-threshold shares ($1k / $10k / $50k) and medians
- A launchpad × age matrix
- The biggest surviving pools in the sample
- An explicit methodology + bias note (see below — we don't hide it)

## Screenshots

**v2 dashboard (current)** — headline alive-rate by pool age, the true-cohort section (tracked since 2026-12-05, day-0 reading 6.3% of 428 cohort pools), and survival by launchpad:

![Launchpad Survival Index dashboard v2 — age buckets, true cohort survival, and per-launchpad survival bars/table](screenshot-v2.png)

**v1 dashboard** — the original cross-sectional view (716 pools sampled): age buckets, per-launchpad bars and threshold table, and the launchpad × age matrix:

![Launchpad Survival Index dashboard v1 — cross-sectional survival by age and launchpad](screenshot-v1.png)

## Setup & run

No build step, no dependencies beyond Python 3 (standard library only).

```bash
# 1. Collect data (takes ~2-3 minutes; free API, rate-limit friendly)
python3 pipeline.py            # writes data.json + cohort outputs (below)

# 2. Serve the dashboard
python3 -m http.server 8000
# open http://localhost:8000
```

Re-run `pipeline.py` any time to refresh the snapshot.

### Daily snapshot / cohort mode

There is no separate mode to enable — **every run is a snapshot run**:

1. The day's raw sample is saved to `snapshots/YYYY-MM-DD.json` (pool address, token, launchpad, creation time, reserve USD, 24h tx count).
2. Pools are merged into `cohort_registry.json`. A pool joins a **launch cohort** only if we first saw it at ≤ 2 days old; its `first_seen` date is its cohort day.
3. Registered pools that appear in today's sample get today's survival check for free (data already in hand). The rest — registered within the last 35 days, prioritised cohort-eligible first, then oldest-check-first — are re-checked via the GeckoTerminal **multi-pool endpoint** (30 addresses per call, capped at 600 pools/run), so a full daily re-check costs only a handful of API calls.
4. `cohort.json` is regenerated with survival at ages **0/1/3/7/14/30 days** since first seen, pooled and per cohort day (plus a per-launchpad pooled breakdown).

So the daily routine is simply: **run `python3 pipeline.py` once a day.** Checkpoints fill in as cohorts age (the 2026-12-05 cohort produces its 1d reading on 2026-12-06, 7d on 2026-12-12, 30d on 2027-01-04, …). Useful flags: `--no-recheck` (skip API re-checks, sample-only checks) and `--recheck-limit N`.

Cohort "alive" = reserve ≥ $10,000 **and** ≥ 1 transaction in the last 24h on the check date.

Optional: copy `.env.example` to `.env` and set `COINGECKO_API_KEY` if you have one. Everything works without it. Separately, if the Muse `custom.coingecko` connector is installed, the pipeline automatically uses the CoinGecko Pro (Analyst) API through its helper — see "How CoinGecko API is used" below; `CG_PRO_HELPER` overrides the helper path.

## How CoinGecko API is used

All pool/token data comes from **GeckoTerminal**, CoinGecko's onchain data product, via its free public API (`https://api.geckoterminal.com/api/v2`, no key required):

- `GET /networks/solana/new_pools` — near-census of the newest launches
- `GET /networks/solana/trending_pools` — pools the market is trading now
- `GET /networks/solana/dexes/{dex}/pools` — per-launchpad samples (pump-fun, pumpswap, letsbonk-fun, raydium-launchlab, meteora-dbc, moonshot, moonit, boop-fun, raydium, meteora)
- `GET /networks/solana/pools/multi/{addresses}` — cohort re-checks: up to 30 registered pool addresses per call (falls back to `GET /networks/solana/pools/{address}` if a batch fails)

Each pool record provides creation time, reserve (liquidity) in USD, 24h volume, 24h transactions, FDV, its DEX, and its base-token mint. The pipeline dedupes pools across sources, classifies each by launchpad of origin, computes age, and aggregates survival statistics into `data.json`, which the static dashboard renders. The same run persists the raw sample as a dated snapshot and updates the cohort registry / `cohort.json` (see "Daily snapshot / cohort mode").

The classic **CoinGecko API** is used for one context number: the SOL/USD price shown in the header — via the Pro API when the connector below is present, otherwise the keyless public endpoint (or `COINGECKO_API_KEY` if set).

**CoinGecko Pro (Analyst plan) — added 2026-12-05.** When the Muse `custom.coingecko` connector is present, the pipeline also calls the Pro API through the connector's `cg.py` helper (registered key injected by surrogate; the pipeline never reads or stores it; path overridable via `CG_PRO_HELPER`):

- `GET /api/v3/onchain/pools/megafilter?networks=solana&pool_created_hour_min/max=…&sort=pool_created_at_desc` — **age-window targeted sampling**: the free feeds cannot filter pools by age, megafilter can, so it specifically backfills the older buckets (1–7d, 7–30d, 30d+) that the cross-section otherwise draws only from trending lists. One honest integration quirk: the helper caps its printed output at 4,000 characters, so megafilter list responses arrive truncated — the pipeline salvages only the *complete* pool objects from each response (~2 per call, striding through the sorted list via `page`) and discards partial tail objects. In the 2026-12-05 run this added 20 pools the free feeds had not returned, across all four age windows.
- `GET /api/v3/simple/price` (Pro) — the SOL/USD header context.

If the helper is absent or a Pro call fails, the pipeline runs exactly as before on the free tier and says so in its output. Today's cross-section (743 pools) merges two same-day runs — the free GeckoTerminal connection was intermittently dropping responses mid-run — deduped by pool address; this is recorded in `data.json`'s methodology note.

## How Solana is used

- The dataset is entirely **Solana onchain state**: every pool, token mint, reserve and trade figure describes live Solana DEX pools indexed by GeckoTerminal.
- Launchpad attribution uses Solana mint addresses themselves: pump.fun mints end in `pump`, LetsBONK mints end in `bonk` — a token keeps its origin even after graduating to PumpSwap, Raydium or Meteora, and the classifier uses that before falling back to the pool's DEX.
- The product is read-only analytics over Solana: no wallet, signing or transactions are needed to use it.

## Methodology & limitations (honest version)

This page carries **two different measurements**, and they are labelled as such:

- **Cross-section = upper bound.** The age-bucket / launchpad numbers come from one day's sample. The <24h bucket comes from the new-pools feed and is close to a census of launches. Older buckets are sampled from trending and per-DEX top pools, which over-represent survivors — so cross-sectional 7–30d / 30d+ alive rates are **upper bounds**. The dashboard prints this warning next to the numbers.
- **Cohort = measured.** Since 2026-12-05, every run registers pools first seen at ≤ 2 days old into that day's cohort (`cohort_registry.json`, raw samples in `snapshots/`) and re-checks them on later runs. A cohort's membership is fixed at launch — no survivor can enter late — so survival at 1/3/7/14/30 days is measured on the same set of launches. The trade-off: checkpoints only exist once real time has passed, and pools the daily sample misses on a check day are re-checked via the API (multi-pool endpoint), with any pool the API no longer returns simply not counted at that checkpoint rather than assumed dead.
- **Attribution is a heuristic.** Mint suffix first, DEX second. Tokens that migrated through paths we can't see, or launchpads with no distinctive suffix/DEX, can be mis-grouped into their current venue or "Other venues".
- **"Alive" is a liquidity definition**, not a judgement on a token's legitimacy or community. (Cohort checks use reserve ≥ $10k and ≥ 1 trade in 24h; the v1 cross-section uses reserve ≥ $10k and 24h volume > $0 — near-identical in practice.)
- Free-tier rate limits cap cross-section sample sizes (~700 pools per run); cohort re-checks are batched (30 addresses/call) so they stay cheap as the registry grows. The Analyst plan (connected 2026-12-05) adds megafilter age-window sampling (see "How CoinGecko API is used"), but its list responses are bottlenecked by the connector helper's 4,000-char output cap (~2 complete pools salvaged per call), so the free feeds remain the bulk sample source; historical backfill beyond megafilter's windows is still outstanding.

## Roadmap

1. ✅ Daily snapshot store → true cohort survival tracking (v2, this version)
2. 🟡 Analyst-key endpoints: megafilter age-window sampling + Pro SOL price ✅ (2026-12-05); historical pool creation backfill still to do
3. Per-token drill-down pages and embeddable charts for writers/newsletters
4. "Launch day vs day-7" liquidity decay curves per launchpad; Kaplan–Meier-style cohort curves once several cohort days have aged

## Attribution

Data: [GeckoTerminal](https://www.geckoterminal.com) by [CoinGecko](https://www.coingecko.com). Not financial advice.
