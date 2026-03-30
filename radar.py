#!/usr/bin/env python33
"""
Market Radar — Multi-source financial intelligence scanner.

Pulls data from free APIs and produces a unified market snapshot.
No API keys needed. No heavy dependencies.

Sources:
  - CoinGecko: crypto prices, market cap, volume
  - Alternative.me: Fear & Greed index
  - DeFiLlama: DeFi TVL across chains
  - Yahoo Finance (unofficial): stocks, indices, forex

Usage:
  python radar.py                  # full scan
  python radar.py --crypto-only    # just crypto
  python radar.py --json           # machine-readable output
"""

import sys
import json
import time
import argparse
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict
from typing import Optional
import requests

# ─── Config ──────────────────────────────────────────────────────────────────

TIMEOUT = 15  # seconds per request
HEADERS = {"User-Agent": "MarketRadar/1.0"}

# Coins we always track
WATCHLIST = ["bitcoin", "ethereum", "solana", "cardano", "polkadot"]

# Major indices / forex to pull via Yahoo
YAHOO_SYMBOLS = {
    "S&P 500": "^GSPC",
    "NASDAQ": "^IXIC",
    "Gold": "GC=F",
    "EUR/USD": "EURUSD=X",
    "DXY (Dollar Index)": "DX-Y.NYB",
}


# ─── Data Classes ────────────────────────────────────────────────────────────

@dataclass
class CoinData:
    id: str
    symbol: str
    name: str
    price: float
    change_24h: float
    change_7d: float
    market_cap: float
    volume_24h: float
    dominance: Optional[float] = None


@dataclass
class MarketSnapshot:
    timestamp: str = ""
    fear_greed: Optional[int] = None
    fear_greed_label: str = ""
    total_market_cap: float = 0
    total_volume_24h: float = 0
    btc_dominance: float = 0
    defi_tvl: float = 0
    coins: list = field(default_factory=list)
    indices: dict = field(default_factory=dict)
    radar_score: float = 0
    radar_signal: str = ""


# ─── Fetchers ────────────────────────────────────────────────────────────────

def fetch_json(url: str, params: dict = None) -> dict | list | None:
    """Fetch JSON with error handling. Returns None on failure."""
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"  ⚠ {url.split('/')[2]}: {e}", file=sys.stderr)
        return None


def fetch_fear_greed() -> tuple[int, str]:
    """Alternative.me Fear & Greed index (0-100)."""
    data = fetch_json("https://api.alternative.me/fng/?limit=1")
    if data and "data" in data:
        entry = data["data"][0]
        return int(entry["value"]), entry["value_classification"]
    return 0, "Unknown"


def fetch_coingecko(ids: list[str]) -> list[CoinData]:
    """CoinGecko free API — market data for a list of coin IDs."""
    params = {
        "vs_currency": "usd",
        "ids": ",".join(ids),
        "order": "market_cap_desc",
        "sparkline": "false",
        "price_change_percentage": "24h,7d",
    }
    data = fetch_json(
        "https://api.coingecko.com/api/v3/coins/markets",
        params=params,
    )
    coins = []
    if not data:
        return coins
    for c in data:
        coins.append(CoinData(
            id=c["id"],
            symbol=c["symbol"].upper(),
            name=c["name"],
            price=c["current_price"] or 0,
            change_24h=c.get("price_change_percentage_24h") or 0,
            change_7d=c.get("price_change_percentage_7d_in_currency") or 0,
            market_cap=c.get("market_cap") or 0,
            volume_24h=c.get("total_volume") or 0,
            dominance=round(
                c.get("market_cap", 0) / 1e12, 2
            ) if c["id"] == "bitcoin" else None,
        ))
    return coins


def fetch_global() -> dict:
    """CoinGecko global market data."""
    data = fetch_json("https://api.coingecko.com/api/v3/global")
    if data and "data" in data:
        g = data["data"]
        return {
            "total_market_cap": g.get("total_market_cap", {}).get("usd", 0),
            "total_volume_24h": g.get("total_volume", {}).get("usd", 0),
            "btc_dominance": round(g.get("market_cap_percentage", {}).get("btc", 0), 1),
        }
    return {"total_market_cap": 0, "total_volume_24h": 0, "btc_dominance": 0}


def fetch_defi_tvl() -> float:
    """DeFiLlama — total DeFi TVL."""
    data = fetch_json("https://api.llama.fi/v2/historicalChainTvl")
    if data and len(data) > 0:
        return data[-1].get("tvl", 0)
    return 0


def fetch_yahoo(symbol: str) -> dict:
    """Yahoo Finance v8 quote (unofficial)."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {"range": "5d", "interval": "1d"}
    data = fetch_json(url, params=params)
    if not data:
        return {"price": 0, "change_pct": 0}
    try:
        meta = data["chart"]["result"][0]["meta"]
        price = meta.get("regularMarketPrice", 0)
        prev = meta.get("chartPreviousClose", price)
        change = round((price - prev) / prev * 100, 2) if prev else 0
        return {"price": round(price, 2), "change_pct": change}
    except (KeyError, IndexError, TypeError):
        return {"price": 0, "change_pct": 0}


# ─── Analysis ────────────────────────────────────────────────────────────────

def compute_radar_score(snapshot: MarketSnapshot) -> tuple[float, str]:
    """
    Composite score 0-100 based on multiple signals.
    >70 = BULLISH, 40-70 = NEUTRAL, <40 = BEARISH
    
    This is intentionally simple — a real system would weight things
    differently, but it demonstrates the concept.
    """
    scores = []

    # Fear & Greed (inverted for contrarian view: extreme fear = opportunity)
    if snapshot.fear_greed:
        # Map 0-100 to 0-100 but with contrarian lean
        fg_score = 100 - snapshot.fear_greed  # extreme fear → high score
        scores.append(("fear_greed_contrarian", fg_score, 0.2))

    # BTC momentum (7d change)
    btc = next((c for c in snapshot.coins if c.id == "bitcoin"), None)
    if btc:
        # Normalize: -20% → 0, 0% → 50, +20% → 100
        momentum = max(0, min(100, 50 + btc.change_7d * 2.5))
        scores.append(("btc_momentum", momentum, 0.25))

    # Market breadth: how many of our watchlist are green 24h?
    if snapshot.coins:
        green = sum(1 for c in snapshot.coins if c.change_24h > 0)
        breadth = green / len(snapshot.coins) * 100
        scores.append(("market_breadth", breadth, 0.15))

    # Volume signal: higher volume = more conviction
    if snapshot.total_volume_24h and snapshot.total_market_cap:
        vol_ratio = snapshot.total_volume_24h / snapshot.total_market_cap
        # Typical range: 0.02-0.10. Higher = more active
        vol_score = min(100, vol_ratio * 1000)
        scores.append(("volume_activity", vol_score, 0.1))

    # BTC dominance trend (high dominance = risk-off = slightly bearish for alts)
    if snapshot.btc_dominance:
        dom_score = max(0, min(100, 100 - (snapshot.btc_dominance - 40) * 2))
        scores.append(("dominance", dom_score, 0.1))

    # Indices (S&P 500 momentum)
    sp500 = snapshot.indices.get("S&P 500", {})
    if sp500.get("change_pct"):
        idx_score = max(0, min(100, 50 + sp500["change_pct"] * 5))
        scores.append(("sp500", idx_score, 0.2))

    if not scores:
        return 50.0, "UNKNOWN"

    total_weight = sum(w for _, _, w in scores)
    weighted = sum(s * w for _, s, w in scores) / total_weight

    if weighted >= 65:
        signal = "🟢 BULLISH"
    elif weighted >= 45:
        signal = "🟡 NEUTRAL"
    else:
        signal = "🔴 BEARISH"

    return round(weighted, 1), signal


# ─── Output ──────────────────────────────────────────────────────────────────

def fmt_usd(n: float) -> str:
    """Format large numbers as $X.XXt / $X.XXb / $X.XXm."""
    if n >= 1e12:
        return f"${n/1e12:.2f}t"
    if n >= 1e9:
        return f"${n/1e9:.2f}b"
    if n >= 1e6:
        return f"${n/1e6:.1f}m"
    return f"${n:,.2f}"


def fmt_pct(n: float) -> str:
    """Format percentage with color indicator."""
    arrow = "▲" if n > 0 else "▼" if n < 0 else "─"
    return f"{arrow} {abs(n):.2f}%"


def print_report(snap: MarketSnapshot):
    """Pretty-print the market snapshot."""
    print()
    print("=" * 60)
    print(f"  📡 MARKET RADAR — {snap.timestamp}")
    print("=" * 60)

    # Global crypto
    print()
    print("  🌍 CRYPTO MARKET")
    print(f"  Total Market Cap:    {fmt_usd(snap.total_market_cap)}")
    print(f"  24h Volume:          {fmt_usd(snap.total_volume_24h)}")
    print(f"  BTC Dominance:       {snap.btc_dominance}%")
    print(f"  Fear & Greed:        {snap.fear_greed}/100 ({snap.fear_greed_label})")
    if snap.defi_tvl:
        print(f"  DeFi TVL:            {fmt_usd(snap.defi_tvl)}")

    # Coins
    print()
    print("  💰 WATCHLIST")
    print(f"  {'Name':<16} {'Price':>12} {'24h':>10} {'7d':>10} {'MCap':>12}")
    print("  " + "─" * 62)
    for c in snap.coins:
        price_str = f"${c.price:,.2f}" if c.price < 100000 else fmt_usd(c.price)
        print(
            f"  {c.name:<16} {price_str:>12} "
            f"{fmt_pct(c.change_24h):>10} "
            f"{fmt_pct(c.change_7d):>10} "
            f"{fmt_usd(c.market_cap):>12}"
        )

    # Indices
    if snap.indices:
        print()
        print("  📈 TRADITIONAL MARKETS")
        for name, data in snap.indices.items():
            p = data.get("price", 0)
            ch = data.get("change_pct", 0)
            price_str = f"${p:,.2f}" if "USD" in name or name == "Gold" else f"{p:,.2f}"
            print(f"  {name:<20} {price_str:>14}  {fmt_pct(ch):>10}")

    # Radar
    print()
    print("  " + "─" * 56)
    print(f"  🎯 RADAR SCORE: {snap.radar_score}/100  {snap.radar_signal}")
    print("  " + "─" * 56)
    print()


def to_json(snap: MarketSnapshot) -> str:
    """Serialize to JSON."""
    return json.dumps(asdict(snap), indent=2, default=str)


# ─── Main ────────────────────────────────────────────────────────────────────

def scan(crypto_only: bool = False) -> MarketSnapshot:
    """Run a full market scan."""
    snap = MarketSnapshot(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )

    print("\n  ⏳ Scanning markets...")

    # 1. Fear & Greed
    print("  [1/5] Fear & Greed Index")
    snap.fear_greed, snap.fear_greed_label = fetch_fear_greed()
    time.sleep(0.5)

    # 2. Global crypto
    print("  [2/5] Global crypto data")
    global_data = fetch_global()
    snap.total_market_cap = global_data["total_market_cap"]
    snap.total_volume_24h = global_data["total_volume_24h"]
    snap.btc_dominance = global_data["btc_dominance"]
    time.sleep(0.5)

    # 3. Coin prices
    print("  [3/5] Coin market data")
    snap.coins = fetch_coingecko(WATCHLIST)
    time.sleep(1)  # CoinGecko rate limit

    # 4. DeFi TVL
    print("  [4/5] DeFi TVL")
    snap.defi_tvl = fetch_defi_tvl()
    time.sleep(0.5)

    # 5. Traditional markets (skip if crypto-only)
    if not crypto_only:
        print("  [5/5] Traditional markets")
        for name, symbol in YAHOO_SYMBOLS.items():
            snap.indices[name] = fetch_yahoo(symbol)
            time.sleep(0.3)
    else:
        print("  [5/5] Skipping traditional markets (--crypto-only)")

    # Compute score
    snap.radar_score, snap.radar_signal = compute_radar_score(snap)

    return snap


def main():
    parser = argparse.ArgumentParser(description="Market Radar — Multi-source financial scanner")
    parser.add_argument("--crypto-only", action="store_true", help="Skip traditional markets")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    snap = scan(crypto_only=args.crypto_only)

    if args.json:
        print(to_json(snap))
    else:
        print_report(snap)


if __name__ == "__main__":
    main()
