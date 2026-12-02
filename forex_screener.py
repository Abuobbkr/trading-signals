import os
from datetime import datetime, timezone
import pandas as pd
import requests
import yfinance as yf

# Your 8 Forex pairs mapped to Yahoo Finance symbols
FOREX_PAIRS = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "AUDUSD": "AUDUSD=X",
    "NZDUSD": "NZDUSD=X",
    "USDCHF": "USDCHF=X",
    "USDCAD": "USDCAD=X",
    "USDJPY": "USDJPY=X",
    "GBPJPY": "GBPJPY=X",
}


def format_fx_price(pair: str, price: float) -> str:
    """Format JPY pairs to 3 decimals and all other FX pairs to 5 decimals."""
    return f"{price:.3f}" if "JPY" in pair else f"{price:.5f}"


def check_daily_ema50(pair: str, yf_symbol: str) -> dict | None:
    """Fetch 1D candles and return pair details if latest close is above EMA 50."""
    try:
        df = yf.Ticker(yf_symbol).history(period="1y", interval="1d")
    except Exception as exc:
        print(f"[WARN] Failed to fetch {pair}: {exc}")
        return None

    if df is None or df.empty:
        return None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.dropna(subset=["Close"]).copy()
    if len(df) < 50:
        return None

    # Calculate 50-period Exponential Moving Average on Daily timeframe
    df["ema50"] = df["Close"].ewm(span=50, adjust=False).mean()

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    close_price = float(latest["Close"])
    ema50_val = float(latest["ema50"])

    if close_price <= ema50_val:
        return None

    pct_above = ((close_price - ema50_val) / ema50_val) * 100
    fresh_cross = float(prev["Close"]) <= float(prev["ema50"])
    candle_date = str(df.index[-1])[:10]

    return {
        "pair": pair,
        "close": close_price,
        "ema50": ema50_val,
        "pct_above": pct_above,
        "fresh_cross": fresh_cross,
        "date": candle_date,
    }


def send_to_discord(webhook_url: str, matches: list[dict], total_scanned: int) -> None:
    """Send the Daily EMA 50 results to Discord."""
    if not webhook_url:
        raise ValueError("DISCORD_WEBHOOK_FOREX secret is missing.")

    matches.sort(key=lambda x: x["pct_above"], reverse=True)
    as_of_date = matches[0]["date"] if matches else datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if not matches:
        embed = {
            "title": "📊 Forex Daily (1D) — Above EMA 50",
            "description": f"None of the {total_scanned} pairs are currently above the Daily EMA 50.",
            "color": 0x95A5A6,
            "footer": {"text": f"Timeframe: 1D • Checked: {as_of_date}"},
        }
    else:
        lines = [
            f"`{m['pair']:<7}` Price: **{format_fx_price(m['pair'], m['close'])}** | "
            f"EMA50: `{format_fx_price(m['pair'], m['ema50'])}` (**+{m['pct_above']:.2f}%**)"
            + (" 🆕" if m["fresh_cross"] else "")
            for m in matches
        ]
        embed = {
            "title": "📈 Forex Daily (1D) — Above EMA 50",
            "description": "\n".join(lines),
            "color": 0xF1C40F,
            "footer": {
                "text": f"{len(matches)}/{total_scanned} pairs above Daily EMA 50 • Date: {as_of_date} • 🆕 = Fresh cross"
            },
        }

    response = requests.post(webhook_url, json={"embeds": [embed]}, timeout=15)
    response.raise_for_status()
    print(f"[OK] Sent {len(matches)} matching pairs to Discord.")


def main() -> None:
    webhook_url = os.getenv("DISCORD_WEBHOOK_FOREX", "").strip()
    matches: list[dict] = []

    for pair, yf_symbol in FOREX_PAIRS.items():
        result = check_daily_ema50(pair, yf_symbol)
        if result:
            matches.append(result)

    send_to_discord(webhook_url, matches, len(FOREX_PAIRS))


if __name__ == "__main__":
    main()
