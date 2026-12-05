#!/usr/bin/env python3
"""
Launchpad Survival Index — data pipeline (v2: cross-section + cohort)

Pulls Solana pool data from the FREE GeckoTerminal public API
(https://api.geckoterminal.com/api/v2 — CoinGecko's onchain API, no key
needed) and computes cross-sectional "survival" statistics: of the pools
launched on Solana launchpads, what share still show real liquidity
(reserve >= threshold and traded in the last 24h) at each age bucket,
broken down by launchpad of origin.

Sampling design (see README / dashboard methodology note):
  * new_pools      — near-census of the newest launches (age < ~1 day)
  * trending_pools — pools the market is actually trading right now
  * per-DEX pools  — top pages for each launchpad DEX, which is where
                     older surviving pools are found
This is a cross-sectional snapshot, not a tracked cohort: older age
buckets are drawn mostly from trending / per-DEX samples and therefore
OVER-represent survivors. The numbers answer "among pools visible at
each age today, how many are still alive", and the dashboard says so.

Launchpad attribution heuristic (honest, documented):
  1. Token mint suffix wins: pump.fun mints end in "pump", LetsBONK
     mints end in "bonk" — a token keeps its origin even after it
     graduates to another DEX (e.g. a "pump" token on Raydium).
  2. Otherwise the pool's DEX id maps to a launchpad / venue.
  3. Anything else is grouped as "Other venues".

Usage:  python3 pipeline.py [--out data.json]
Env:    COINGECKO_API_KEY (optional; used only for a SOL price context
        call against the CoinGecko API — everything works without it)
        CG_PRO_HELPER (optional; path to the Muse custom.coingecko
        connector helper cg.py — when present, the CoinGecko Pro API
        (Analyst plan) is used for the megafilter age-window sample and
        the SOL price context; the key itself is never read here)
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

import urllib.request
import urllib.error

GT_BASE = "https://api.geckoterminal.com/api/v2"
NETWORK = "solana"

# Free GeckoTerminal tier is ~30 calls/minute. Stay well under it.
SLEEP_SECONDS = 2.2
MAX_RETRIES = 4

# DEX id -> (launchpad label, is_launchpad_venue)
DEX_MAP = {
    "pump-fun": ("pump.fun", True),
    "pumpswap": ("pump.fun (PumpSwap)", True),
    "letsbonk-fun": ("LetsBONK", True),
    "raydium-launchlab": ("Raydium LaunchLab", True),
    "meteora-dbc": ("Meteora DBC", True),
    "moonshot": ("Moonshot", True),
    "moonit": ("Moonit", True),
    "boop-fun": ("Boop.fun", True),
    "bags-fm": ("BAGS", True),
    "heaven": ("Heaven", True),
    "daos-fun": ("daos.fun", True),
    "raydium": ("Raydium", False),
    "raydium-clmm": ("Raydium", False),
    "meteora": ("Meteora", False),
    "meteora-damm-v2": ("Meteora", False),
    "meteora-dlmm-pro": ("Meteora", False),
    "orca": ("Orca", False),
}

# DEXes whose pool lists we sample directly (launchpads first).
SAMPLE_DEXES = [
    "pump-fun",
    "pumpswap",
    "letsbonk-fun",
    "raydium-launchlab",
    "meteora-dbc",
    "moonshot",
    "moonit",
    "boop-fun",
    "raydium",
    "meteora",
]

NEW_POOL_PAGES = 5        # 20 per page -> ~100 newest launches
TRENDING_PAGES = 5
DEX_PAGES = 3             # per sampled DEX

# "Real liquidity" thresholds (USD reserve in pool)
THRESHOLDS = [1_000, 10_000, 50_000]
PRIMARY_THRESHOLD = 10_000

# --- Cohort tracking (v2) -------------------------------------------------
# Every run also writes a dated snapshot of the raw sample and maintains a
# registry of pools WE have seen, so survival can be measured forward in
# time (a true cohort) instead of only cross-sectionally.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")
REGISTRY_PATH = os.path.join(BASE_DIR, "cohort_registry.json")
COHORT_OUT = os.path.join(BASE_DIR, "cohort.json")

# A pool joins the launch cohort only if we first saw it while it was
# genuinely young; pools first seen already old are registered (and may be
# re-checked) but excluded from cohort survival aggregates — they are
# survivors by construction.
COHORT_MAX_POOL_AGE_AT_FIRST_SEEN_DAYS = 2.0
# Re-check registered pools whose first_seen is at most this many days ago.
COHORT_RECHECK_WINDOW_DAYS = 35
# Survival is reported at these ages (days since first seen).
COHORT_CHECKPOINTS = [0, 1, 3, 7, 14, 30]
# GeckoTerminal's multi-pool endpoint accepts many addresses per call,
# which keeps re-checks well inside the free tier's ~30 calls/minute.
RECHECK_BATCH = 30
RECHECK_MAX_POOLS = 600  # hard cap per run, prioritised (see recheck step)


def gt_get(path, params=None):
    """GET from GeckoTerminal with rate-limit sleep + 429 backoff."""
    url = f"{GT_BASE}{path}"
    if params:
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{url}?{qs}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json;version=20230302",
            "User-Agent": "launchpad-survival-index/1.0 (hackathon research)",
        },
    )
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < MAX_RETRIES - 1:
                wait = 15 * (attempt + 1)
                print(f"  429 rate-limited, backing off {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            print(f"  HTTP {e.code} for {path} (attempt {attempt + 1})", file=sys.stderr)
            if attempt == MAX_RETRIES - 1:
                return None
            time.sleep(5)
        except Exception as e:  # network hiccup etc.
            print(f"  error {e} for {path} (attempt {attempt + 1})", file=sys.stderr)
            if attempt == MAX_RETRIES - 1:
                return None
            time.sleep(5)
        finally:
            time.sleep(SLEEP_SECONDS)
    return None


# --- CoinGecko Pro (Analyst) via the Muse connector helper --------------
# When the custom.coingecko connector is present, its helper (cg.py) serves
# Pro API calls with the registered key injected by surrogate — the key is
# never read or stored here. Pro adds the onchain megafilter endpoint,
# which can target pools by creation-age window (the free feeds cannot),
# improving the older age buckets. Everything degrades gracefully to the
# free tier when the helper is absent or a call fails.
CG_HELPER = os.environ.get(
    "CG_PRO_HELPER",
    os.path.expanduser("~/workspace/custom-connectors/custom.coingecko/bin/cg.py"),
)

# (pool_created_hour_min, pool_created_hour_max, pages) — age-window
# targeted megafilter sampling. The helper caps its printed output at
# 4000 chars, so each call's response arrives truncated; we salvage the
# complete pool objects from the prefix (~2 per call) and stride through
# the sorted list via the page parameter.
MEGAFILTER_WINDOWS = [
    (0, 24, 2),        # <24h
    (24, 168, 2),      # 1-7d
    (168, 720, 3),     # 7-30d
    (720, 24 * 365, 3),  # 30d+
]


def cg_pro_get(path):
    """GET a Pro API path via the connector helper. Returns parsed JSON,
    or {"_truncated_raw": text} when the helper's output cap truncated a
    list response, or None on absence/failure."""
    if not os.path.exists(CG_HELPER):
        return None
    try:
        proc = subprocess.run(
            [sys.executable, CG_HELPER, "get", path],
            capture_output=True, text=True, timeout=60,
        )
    except Exception as e:
        print(f"  Pro helper call failed: {e}", file=sys.stderr)
        return None
    txt = (proc.stdout or "").strip()
    if not txt:
        return None
    try:
        data = json.loads(txt)
    except ValueError:
        return {"_truncated_raw": txt}
    if isinstance(data, dict) and "http_error" in data:
        print(f"  Pro HTTP {data['http_error']} for {path}", file=sys.stderr)
        return None
    return data


def salvage_pool_items(raw):
    """Extract complete JSON:API pool objects from a truncated megafilter
    response by brace-matching each '{"id": ...}' object. Partial tail
    objects are discarded, never guessed."""
    items = []
    i = 0
    while True:
        j = raw.find('{"id":', i)
        if j < 0:
            break
        depth = 0
        k = j
        in_str = False
        esc = False
        while k < len(raw):
            c = raw[k]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        break
            k += 1
        if depth != 0 or k >= len(raw):
            break  # truncated tail object — stop
        try:
            obj = json.loads(raw[j : k + 1])
        except ValueError:
            i = j + 1
            continue
        if obj.get("type") == "pool" and obj.get("attributes", {}).get("address"):
            items.append(obj)
        i = k + 1
    return items


def parse_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def classify_origin(base_token_addr, dex_id):
    """Return (launchpad_label, basis) — see module docstring."""
    if base_token_addr:
        if base_token_addr.endswith("pump"):
            return "pump.fun", "token suffix 'pump'"
        if base_token_addr.endswith("bonk"):
            return "LetsBONK", "token suffix 'bonk'"
    if dex_id in DEX_MAP:
        label, is_lp = DEX_MAP[dex_id]
        return label, "pool DEX" if is_lp else "pool DEX (general venue)"
    return "Other venues", "unmapped DEX"


def age_bucket(days):
    if days < 1:
        return "<24h"
    if days < 7:
        return "1-7d"
    if days < 30:
        return "7-30d"
    return "30d+"


BUCKETS = ["<24h", "1-7d", "7-30d", "30d+"]


def pool_record(item, source, now):
    attrs = item.get("attributes", {})
    rel = item.get("relationships", {})
    dex_id = (rel.get("dex", {}).get("data") or {}).get("id", "unknown")
    base_id = (rel.get("base_token", {}).get("data") or {}).get("id", "")
    base_addr = base_id.split("_", 1)[1] if "_" in base_id else base_id

    created_raw = attrs.get("pool_created_at")
    if not created_raw:
        return None
    try:
        created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    age_days = max(0.0, (now - created).total_seconds() / 86400.0)

    reserve = parse_float(attrs.get("reserve_in_usd"))
    vol24 = parse_float((attrs.get("volume_usd") or {}).get("h24"))
    tx24 = attrs.get("transactions", {}).get("h24", {}) or {}
    txns24 = int(tx24.get("buys", 0) or 0) + int(tx24.get("sells", 0) or 0)

    launchpad, basis = classify_origin(base_addr, dex_id)
    alive = reserve >= PRIMARY_THRESHOLD and vol24 > 0

    return {
        "pool": attrs.get("address"),
        "name": attrs.get("name"),
        "dex": dex_id,
        "launchpad": launchpad,
        "attribution": basis,
        "base_token": base_addr,
        "created_at": created_raw,
        "age_days": round(age_days, 3),
        "bucket": age_bucket(age_days),
        "reserve_usd": round(reserve, 2),
        "volume_h24_usd": round(vol24, 2),
        "txns_h24": txns24,
        "fdv_usd": round(parse_float(attrs.get("fdv_usd")), 2),
        "alive": alive,
        "source": source,
    }


def stats_for(records):
    n = len(records)
    if n == 0:
        return {"n": 0}
    alive_n = sum(1 for r in records if r["alive"])
    out = {
        "n": n,
        "alive_n": alive_n,
        "alive_pct": round(100.0 * alive_n / n, 1),
        "median_reserve_usd": _median([r["reserve_usd"] for r in records]),
        "median_volume_h24_usd": _median([r["volume_h24_usd"] for r in records]),
    }
    for t in THRESHOLDS:
        key = f"ge_{t}"
        out[key] = round(
            100.0 * sum(1 for r in records if r["reserve_usd"] >= t) / n, 1
        )
    return out


def _median(values):
    if not values:
        return 0.0
    s = sorted(values)
    mid = len(s) // 2
    if len(s) % 2:
        return round(s[mid], 2)
    return round((s[mid - 1] + s[mid]) / 2, 2)


def sol_price_context():
    """Optional CoinGecko (non-onchain) API call for SOL price context.

    Works with no key (public endpoint), or with COINGECKO_API_KEY set
    (sent as demo/pro header depending on host). Failure-tolerant.
    """
    pro = cg_pro_get("/api/v3/simple/price?ids=solana&vs_currencies=usd")
    if pro and "_truncated_raw" not in pro:
        usd = (pro.get("solana") or {}).get("usd")
        if usd:
            return {"sol_usd": usd, "source": "CoinGecko Pro API (Analyst, via connector)"}
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    url = "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd"
    headers = {"Accept": "application/json"}
    if key:
        headers["x-cg-demo-api-key"] = key
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"sol_usd": data.get("solana", {}).get("usd"), "source": "CoinGecko API"}
    except Exception as e:
        print(f"  SOL price context unavailable: {e}", file=sys.stderr)
        return {"sol_usd": None, "source": None}


def cohort_alive(reserve_usd, txns_h24):
    """Cohort 'alive' definition: reserve >= $10k AND at least one trade
    (buy or sell) in the last 24h. (The v1 cross-section uses 24h volume
    > $0 instead; the two are near-identical in practice.)"""
    return reserve_usd >= PRIMARY_THRESHOLD and txns_h24 > 0


def slim_record(r):
    """The per-pool fields persisted in snapshots / the cohort registry."""
    return {
        "pool": r["pool"],
        "name": r["name"],
        "dex": r["dex"],
        "launchpad": r["launchpad"],
        "base_token": r["base_token"],
        "created_at": r["created_at"],
        "reserve_usd": r["reserve_usd"],
        "txns_h24": r["txns_h24"],
        "volume_h24_usd": r["volume_h24_usd"],
        "alive_cohort": cohort_alive(r["reserve_usd"], r["txns_h24"]),
    }


def write_snapshot(records, today, now):
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    path = os.path.join(SNAPSHOT_DIR, f"{today}.json")
    payload = {
        "date": today,
        "generated_at": now.isoformat(),
        "network": NETWORK,
        "pool_count": len(records),
        "pools": [slim_record(r) for r in records],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, ensure_ascii=False)
    return path


def load_registry():
    if os.path.exists(REGISTRY_PATH):
        try:
            with open(REGISTRY_PATH, encoding="utf-8") as f:
                reg = json.load(f)
            if isinstance(reg.get("pools"), dict):
                return reg
        except Exception as e:
            print(f"  registry unreadable ({e}); starting fresh", file=sys.stderr)
    return {"version": 1, "pools": {}}


def save_registry(reg):
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=1, ensure_ascii=False, sort_keys=True)


def _record_check(entry, today, reserve_usd, txns_h24):
    """Append (or replace today's) survival check on a registry entry."""
    first_seen = datetime.fromisoformat(entry["first_seen"]).date()
    today_d = datetime.fromisoformat(today).date()
    age_days = (today_d - first_seen).days
    check = {
        "date": today,
        "age_days": age_days,
        "reserve_usd": round(reserve_usd, 2),
        "txns_h24": int(txns_h24),
        "alive": cohort_alive(reserve_usd, txns_h24),
    }
    checks = [c for c in entry.get("checks", []) if c["date"] != today]
    checks.append(check)
    checks.sort(key=lambda c: c["date"])
    entry["checks"] = checks
    entry["last_checked"] = today


def update_registry(reg, records, today):
    """Register newly seen pools and record today's check for every
    registered pool that appears in today's sample (no extra API calls).
    Returns (n_new, n_checked_from_sample)."""
    pools = reg["pools"]
    n_new = 0
    for r in records:
        addr = r["pool"]
        if addr not in pools:
            pools[addr] = {
                "pool": addr,
                "base_token": r["base_token"],
                "name": r["name"],
                "dex": r["dex"],
                "launchpad": r["launchpad"],
                "created_at": r["created_at"],
                "first_seen": today,
                "age_at_first_seen_days": r["age_days"],
                "cohort_eligible": (
                    r["age_days"] <= COHORT_MAX_POOL_AGE_AT_FIRST_SEEN_DAYS
                ),
                "checks": [],
            }
            n_new += 1
    n_checked = 0
    by_addr = {r["pool"]: r for r in records}
    for addr, entry in pools.items():
        r = by_addr.get(addr)
        if r is not None:
            _record_check(entry, today, r["reserve_usd"], r["txns_h24"])
            n_checked += 1
    return n_new, n_checked


def _parse_pool_check(item):
    """(address, reserve_usd, txns_h24) from a GeckoTerminal pool object."""
    attrs = item.get("attributes", {})
    addr = attrs.get("address")
    if not addr:
        return None
    tx24 = attrs.get("transactions", {}).get("h24", {}) or {}
    txns = int(tx24.get("buys", 0) or 0) + int(tx24.get("sells", 0) or 0)
    return addr, parse_float(attrs.get("reserve_in_usd")), txns


def recheck_registered(reg, sampled_addrs, today, max_pools=RECHECK_MAX_POOLS):
    """Re-check registered pools NOT in today's sample via the API.

    Scope: first_seen within the last COHORT_RECHECK_WINDOW_DAYS days and
    no check recorded today yet. Priority: cohort-eligible pools first,
    then oldest last-check, then youngest first_seen — so the pools that
    feed the survival curve are refreshed first if the cap binds.
    Uses /networks/solana/pools/multi/{addr,addr,...} (RECHECK_BATCH per
    call); falls back to the single-pool endpoint per address if a batch
    call fails outright. Returns (n_rechecked, n_calls)."""
    today_d = datetime.fromisoformat(today).date()
    candidates = []
    for addr, entry in reg["pools"].items():
        if addr in sampled_addrs:
            continue
        first_seen_d = datetime.fromisoformat(entry["first_seen"]).date()
        if (today_d - first_seen_d).days > COHORT_RECHECK_WINDOW_DAYS:
            continue
        if any(c["date"] == today for c in entry.get("checks", [])):
            continue
        candidates.append(entry)
    candidates.sort(
        key=lambda e: (
            0 if e.get("cohort_eligible") else 1,
            e.get("last_checked") or "",
            e["first_seen"],
        )
    )
    candidates = candidates[:max_pools]
    if not candidates:
        return 0, 0

    n_calls = 0
    found = {}
    addrs = [e["pool"] for e in candidates]
    for i in range(0, len(addrs), RECHECK_BATCH):
        batch = addrs[i : i + RECHECK_BATCH]
        payload = gt_get(f"/networks/{NETWORK}/pools/multi/{','.join(batch)}")
        n_calls += 1
        if payload and payload.get("data"):
            for item in payload["data"]:
                parsed = _parse_pool_check(item)
                if parsed:
                    found[parsed[0]] = parsed[1:]
        else:
            # Batch failed (or empty): fall back to one-by-one lookups.
            for addr in batch:
                one = gt_get(f"/networks/{NETWORK}/pools/{addr}")
                n_calls += 1
                if one and one.get("data"):
                    parsed = _parse_pool_check(one["data"])
                    if parsed:
                        found[parsed[0]] = parsed[1:]
    n_rechecked = 0
    for entry in candidates:
        got = found.get(entry["pool"])
        if got is not None:
            _record_check(entry, today, got[0], got[1])
            n_rechecked += 1
    return n_rechecked, n_calls


def _checkpoint_stats(pools_entries, checkpoint):
    """Survival at one age checkpoint across a set of registry entries.

    A pool counts at checkpoint k if it has a check whose age is within
    0.75 days of k (daily runs land almost exactly on k); the closest
    check wins."""
    n = 0
    alive_n = 0
    for entry in pools_entries:
        best = None
        for c in entry.get("checks", []):
            delta = abs(c["age_days"] - checkpoint)
            if delta <= 0.75 and (best is None or delta < best[0]):
                best = (delta, c)
        if best is not None:
            n += 1
            if best[1]["alive"]:
                alive_n += 1
    if n == 0:
        return {"n_checked": 0, "alive_n": 0, "alive_pct": None}
    return {
        "n_checked": n,
        "alive_n": alive_n,
        "alive_pct": round(100.0 * alive_n / n, 1),
    }


def build_cohort_output(reg, today):
    """Aggregate the registry into the dashboard-facing cohort.json."""
    eligible = [e for e in reg["pools"].values() if e.get("cohort_eligible")]
    by_day = {}
    for e in eligible:
        by_day.setdefault(e["first_seen"], []).append(e)

    def checkpoint_block(entries):
        return {
            str(cp): _checkpoint_stats(entries, cp) for cp in COHORT_CHECKPOINTS
        }

    cohorts = {}
    for day in sorted(by_day):
        entries = by_day[day]
        by_lp = {}
        for lp in sorted({e["launchpad"] for e in entries}):
            by_lp[lp] = sum(1 for e in entries if e["launchpad"] == lp)
        cohorts[day] = {
            "first_seen": day,
            "n": len(entries),
            "by_launchpad": by_lp,
            "checkpoints": checkpoint_block(entries),
        }

    pooled_by_launchpad = {}
    for lp in sorted({e["launchpad"] for e in eligible}):
        entries = [e for e in eligible if e["launchpad"] == lp]
        pooled_by_launchpad[lp] = {
            "n": len(entries),
            "checkpoints": checkpoint_block(entries),
        }

    tracking_since = min(by_day) if by_day else today
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tracking_since": tracking_since,
        "alive_definition": (
            f"Pool reserve >= ${PRIMARY_THRESHOLD:,} USD and at least one "
            "transaction (buy or sell) in the last 24h, measured on the "
            "check date."
        ),
        "checkpoints_days": COHORT_CHECKPOINTS,
        "registered_pools_total": len(reg["pools"]),
        "cohort_pools_total": len(eligible),
        "cohorts": cohorts,
        "pooled": {"n": len(eligible), "checkpoints": checkpoint_block(eligible)},
        "pooled_by_launchpad": pooled_by_launchpad,
        "methodology": (
            "True cohort: a pool enters a cohort on the first day our daily "
            "snapshot sees it, only if the pool was at most "
            f"{COHORT_MAX_POOL_AGE_AT_FIRST_SEEN_DAYS:g} days old at that "
            "moment (a genuine launch cohort). Every later run re-checks "
            "registered pools (from the day's sample when they appear in "
            "it, otherwise via the GeckoTerminal multi-pool endpoint) and "
            "records alive/dead at ages 0/1/3/7/14/30 days since first "
            "seen. Unlike the cross-section, no survivor can enter a "
            "cohort late — so these rates are measured, not upper bounds. "
            "Early checkpoints fill in as the cohorts age."
        ),
    }
    with open(COHORT_OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "data.json"))
    ap.add_argument(
        "--no-recheck",
        action="store_true",
        help="skip API re-checks of previously registered cohort pools",
    )
    ap.add_argument(
        "--recheck-limit",
        type=int,
        default=RECHECK_MAX_POOLS,
        help="max registered pools to re-check via the API this run",
    )
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    pools = {}  # pool address -> record (dedup across sources)

    def ingest(payload, source):
        if not payload:
            return 0
        added = 0
        for item in payload.get("data", []):
            rec = pool_record(item, source, now)
            if rec and rec["pool"] and rec["pool"] not in pools:
                pools[rec["pool"]] = rec
                added += 1
        return added

    print("Fetching new pools (launch census)...")
    for page in range(1, NEW_POOL_PAGES + 1):
        payload = gt_get(f"/networks/{NETWORK}/new_pools", {"page": page})
        print(f"  page {page}: +{ingest(payload, 'new_pools')} pools")

    print("Fetching trending pools...")
    for page in range(1, TRENDING_PAGES + 1):
        payload = gt_get(f"/networks/{NETWORK}/trending_pools", {"page": page})
        print(f"  page {page}: +{ingest(payload, 'trending_pools')} pools")

    print("Fetching per-DEX pool samples...")
    for dex in SAMPLE_DEXES:
        for page in range(1, DEX_PAGES + 1):
            payload = gt_get(f"/networks/{NETWORK}/dexes/{dex}/pools", {"page": page})
            added = ingest(payload, f"dex:{dex}")
            if page == 1:
                print(f"  {dex}: +{added} pools (page 1)")

    # --- CoinGecko Pro megafilter: age-window targeted sample -----------
    # The free feeds cannot filter by pool age; megafilter can, which is
    # exactly what the older (survivor-biased) buckets need. Responses
    # arrive truncated by the connector helper's output cap, so complete
    # pool objects are salvaged from each call (~2/call) across several
    # pages of the creation-desc sorted list.
    pro_added = 0
    if os.path.exists(CG_HELPER):
        print("Fetching CoinGecko Pro megafilter (age-window targeted)...")
        for h_min, h_max, pages in MEGAFILTER_WINDOWS:
            for page in range(1, pages + 1):
                path = (
                    "/api/v3/onchain/pools/megafilter"
                    f"?page={page}&networks={NETWORK}"
                    f"&pool_created_hour_min={h_min}&pool_created_hour_max={h_max}"
                    "&sort=pool_created_at_desc"
                )
                resp = cg_pro_get(path)
                items = []
                if resp and "_truncated_raw" in resp:
                    items = salvage_pool_items(resp["_truncated_raw"])
                elif resp:
                    items = [
                        it for it in resp.get("data", [])
                        if it.get("attributes", {}).get("address")
                    ]
                added = ingest({"data": items}, "pro_megafilter")
                pro_added += added
                print(f"  window {h_min}-{h_max}h page {page}: "
                      f"{len(items)} complete pools, +{added} new")
    else:
        print("CoinGecko Pro helper not found — free-tier sources only.")

    records = list(pools.values())
    print(f"Total unique pools sampled: {len(records)}")
    if not records:
        print("ERROR: no data collected — not writing output.", file=sys.stderr)
        sys.exit(1)

    # --- cohort tracking (v2) -----------------------------------------
    # Order matters: snapshot today's raw sample, register/check pools
    # from the sample (free — data already in hand), THEN spend API
    # calls re-checking registered pools the sample didn't cover.
    today = now.date().isoformat()
    snap_path = write_snapshot(records, today, now)
    print(f"Wrote snapshot {snap_path}")

    reg = load_registry()
    n_new, n_from_sample = update_registry(reg, records, today)
    print(
        f"Cohort registry: +{n_new} new pools "
        f"({sum(1 for r in records if r['age_days'] <= COHORT_MAX_POOL_AGE_AT_FIRST_SEEN_DAYS)} "
        f"of today's sample were young; registry total "
        f"{len(reg['pools'])}), {n_from_sample} checked from today's sample"
    )
    if args.no_recheck:
        print("Cohort re-checks skipped (--no-recheck)")
    else:
        n_re, n_calls = recheck_registered(
            reg, {r["pool"] for r in records}, today, max_pools=args.recheck_limit
        )
        print(f"Cohort re-checks: {n_re} pools refreshed via {n_calls} API calls")
    save_registry(reg)
    cohort = build_cohort_output(reg, today)
    print(
        f"Wrote {COHORT_OUT}: tracking since {cohort['tracking_since']}, "
        f"{cohort['cohort_pools_total']} cohort pools in "
        f"{len(cohort['cohorts'])} cohort day(s)"
    )

    # --- aggregate ---------------------------------------------------
    by_launchpad = {}
    for lp in sorted({r["launchpad"] for r in records}):
        by_launchpad[lp] = stats_for([r for r in records if r["launchpad"] == lp])

    by_bucket = {}
    for b in BUCKETS:
        by_bucket[b] = stats_for([r for r in records if r["bucket"] == b])

    by_lp_bucket = {}
    for lp in sorted({r["launchpad"] for r in records}):
        by_lp_bucket[lp] = {
            b: stats_for(
                [r for r in records if r["launchpad"] == lp and r["bucket"] == b]
            )
            for b in BUCKETS
        }

    headline = {
        b: by_bucket[b].get("alive_pct") for b in BUCKETS if by_bucket[b].get("n")
    }

    top_survivors = sorted(
        [r for r in records if r["alive"]],
        key=lambda r: r["reserve_usd"],
        reverse=True,
    )[:15]

    out = {
        "generated_at": now.isoformat(),
        "network": NETWORK,
        "sample_size": len(records),
        "alive_definition": (
            f"Pool reserve >= ${PRIMARY_THRESHOLD:,} USD and 24h volume > $0 "
            "at snapshot time."
        ),
        "headline_alive_pct_by_bucket": headline,
        "overall": stats_for(records),
        "by_launchpad": by_launchpad,
        "by_bucket": by_bucket,
        "by_launchpad_bucket": by_lp_bucket,
        "top_survivors": top_survivors,
        "context": sol_price_context(),
        "pro_sources": {
            "megafilter_new_pools_added": pro_added,
            "note": (
                "CoinGecko Pro (Analyst) megafilter sampled pools by "
                "creation-age window via the Muse connector; the helper's "
                "4000-char output cap truncates list responses, so only "
                "complete pool objects salvaged from each response are "
                "counted (see README)."
            ),
        },
        "methodology": {
            "sources": [
                "GeckoTerminal /networks/solana/new_pools (newest launches)",
                "GeckoTerminal /networks/solana/trending_pools",
                "GeckoTerminal /networks/solana/dexes/{dex}/pools for launchpad DEXes",
                "CoinGecko Pro /onchain/pools/megafilter (age-window targeted, Analyst plan)",
            ],
            "attribution": (
                "Token mint suffix first ('pump' -> pump.fun, 'bonk' -> LetsBONK), "
                "otherwise the pool's DEX id mapped to a launchpad/venue."
            ),
            "bias_warning": (
                "Cross-sectional snapshot: the <24h bucket is a near-census of new "
                "launches; older buckets are sampled from trending and per-DEX top "
                "pools, which over-represent survivors, so cross-section rates are "
                "UPPER bounds. Since 2026-12-05 the pipeline also tracks a true "
                "cohort (see cohort.json / the dashboard's cohort section): pools "
                "registered at launch and re-checked daily, whose survival rates "
                "are measured rather than bounded."
            ),
        },
        "attribution": "Data: GeckoTerminal by CoinGecko (CoinGecko onchain API)",
    }

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(f"Wrote {args.out}")
    print("Headline alive % by bucket:", headline)
    for lp, s in sorted(by_launchpad.items(), key=lambda kv: -kv[1].get("n", 0)):
        print(f"  {lp}: n={s.get('n')} alive={s.get('alive_pct')}%")


if __name__ == "__main__":
    main()
