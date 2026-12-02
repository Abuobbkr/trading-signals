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
    """Fetch 1D candles and return whether the latest close is above or below EMA 50."""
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
    prev_close = float(prev["Close"])
    prev_ema50 = float(prev["ema50"])

    is_above = close_price > ema50_val
    prev_above = prev_close > prev_ema50
    fresh_cross = is_above != prev_above

    pct_diff = ((close_price - ema50_val) / ema50_val) * 100
    candle_date = str(df.index[-1])[:10]

    return {
        "pair": pair,
        "close": close_price,
        "ema50": ema50_val,
        "is_above": is_above,
        "pct_diff": pct_diff,
        "fresh_cross": fresh_cross,
        "date": candle_date,
    }


def format_lines(items: list[dict]) -> str:
    """Format pair rows for Discord embed description."""
    if not items:
        return "_None_"

    return "\n".join(
        f"`{m['pair']:<7}` Price: **{format_fx_price(m['pair'], m['close'])}** | "
        f"EMA50: `{format_fx_price(m['pair'], m['ema50'])}` (**{m['pct_diff']:+.2f}%**)"
        + (" 🆕" if m["fresh_cross"] else "")
        for m in items
    )


def send_to_discord(webhook_url: str, results: list[dict], total_scanned: int) -> None:
    """Send both Above EMA 50 and Below EMA 50 embeds in one Discord message."""
    if not webhook_url:
        raise ValueError("DISCORD_WEBHOOK_FOREX secret is missing.")

    above = sorted([r for r in results if r["is_above"]], key=lambda x: x["pct_diff"], reverse=True)
    below = sorted([r for r in results if not r["is_above"]], key=lambda x: x["pct_diff"])

    as_of_date = results[0]["date"] if results else datetime.now(timezone.utc).strftime("%Y-%m-%d")

    above_embed = {
        "title": f"📈 Forex Daily (1D) — Above EMA 50 ({len(above)}/{total_scanned})",
        "description": format_lines(above),
        "color": 0x2ECC71,  # Green
    }

    below_embed = {
        "title": f"📉 Forex Daily (1D) — Below EMA 50 ({len(below)}/{total_scanned})",
        "description": format_lines(below),
        "color": 0xE74C3C,  # Red
        "footer": {
            "text": f"Timeframe: 1D • Date: {as_of_date} • 🆕 = Fresh cross"
        },
    }

    response = requests.post(
        webhook_url,
        json={"embeds": [above_embed, below_embed]},
        timeout=15,
    )
    response.raise_for_status()
    print(f"[OK] Sent report to Discord ({len(above)} above, {len(below)} below).")


def main() -> None:
    webhook_url = os.getenv("DISCORD_WEBHOOK_FOREX", "").strip()
    results: list[dict] = []

    for pair, yf_symbol in FOREX_PAIRS.items():
        result = check_daily_ema50(pair, yf_symbol)
        if result:
            results.append(result)

    send_to_discord(webhook_url, results, len(FOREX_PAIRS))


if __name__ == "__main__":
    main()
