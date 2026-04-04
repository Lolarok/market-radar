# 📡 Market Radar

Multi-source financial intelligence scanner. Pulls real-time data from free APIs and produces a unified market snapshot.

## Sources

| Source | Data | API Key? |
|--------|------|----------|
| CoinGecko | Crypto prices, market cap, volume | ❌ Free |
| Alternative.me | Fear & Greed index | ❌ Free |
| DeFiLlama | DeFi TVL across chains | ❌ Free |
| Yahoo Finance | S&P 500, NASDAQ, Gold, EUR/USD, DXY | ❌ Free (unofficial) |

## Usage

```bash
# Full scan (crypto + traditional markets)
python radar.py

# Crypto only (faster, fewer requests)
python radar.py --crypto-only

# JSON output (for piping to other tools)
python radar.py --json
```

## Radar Score

A composite 0-100 score combining:
- **Fear & Greed** (contrarian: extreme fear = opportunity)
- **BTC 7d momentum** (trend direction)
- **Market breadth** (how many tracked coins are green)
- **Volume activity** (trading conviction)
- **BTC dominance** (risk-on vs risk-off)
- **S&P 500 momentum** (macro backdrop)

```
>65  →  🟢 BULLISH
45-65 →  🟡 NEUTRAL
<45  →  🔴 BEARISH
```

## Requirements

- Python 3.10+
- `requests` (already installed on most systems)

## Extending

Add your own coins to `WATCHLIST` in `radar.py`.
Add your own indices to `YAHOO_SYMBOLS`.
