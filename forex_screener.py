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
    """Fetch 1D candles, check EMA 50 status, Previous Day High/Low, and liquidity sweeps."""
    try:
        df = yf.Ticker(yf_symbol).history(period="1y", interval="1d")
    except Exception as exc:
        print(f"[WARN] Failed to fetch {pair}: {exc}")
        return None

    if df is None or df.empty:
        return None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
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

    # Compare today's active candle against previous completed daily candle
    today_utc = datetime.now(timezone.utc).date()
    latest_candle_date = pd.Timestamp(df.index[-1]).date()

    if latest_candle_date >= today_utc and len(df) >= 2:
        prev_day_candle = df.iloc[-2]
        prev_day_date = str(df.index[-2])[:10]
        prev_high = float(prev_day_candle["High"])
        prev_low = float(prev_day_candle["Low"])

        current_high = float(latest["High"])
        current_low = float(latest["Low"])

        sweeped_high = current_high > prev_high
        sweeped_low = current_low < prev_low
    else:
        # Weekend fallback when no live daily candle is open
        prev_day_candle = df.iloc[-1]
        prev_day_date = str(df.index[-1])[:10]
        prev_high = float(prev_day_candle["High"])
        prev_low = float(prev_day_candle["Low"])
        sweeped_high = False
        sweeped_low = False

    # Setup detection based on EMA 50 trend + Previous Day High/Low sweep
    setup_alert = None
    if not is_above and sweeped_high:
        setup_alert = "🚨 **Sweeped High — Let's look for SELL**"
    elif is_above and sweeped_low:
        setup_alert = "🚨 **Sweeped Low — Let's look for BUY**"

    return {
        "pair": pair,
        "close": close_price,
        "ema50": ema50_val,
        "is_above": is_above,
        "pct_diff": pct_diff,
        "fresh_cross": fresh_cross,
        "date": candle_date,
        "prev_high": prev_high,
        "prev_low": prev_low,
        "prev_date": prev_day_date,
        "setup_alert": setup_alert,
    }


def format_lines(items: list[dict]) -> str:
    """Format pair rows with EMA 50 status, Previous Day High/Low, and sweep alerts."""
    if not items:
        return "_None_"

    rows = []
    for m in items:
        pair = m["pair"]
        cross_tag = " 🆕" if m["fresh_cross"] else ""
        line1 = (
            f"**`{pair}`** — Price: **{format_fx_price(pair, m['close'])}** | "
            f"EMA50: `{format_fx_price(pair, m['ema50'])}` (**{m['pct_diff']:+.2f}%**){cross_tag}"
        )
        line2 = (
            f"↳ Prev Day (`{m['prev_date']}`): "
            f"High **`{format_fx_price(pair, m['prev_high'])}`** | "
            f"Low **`{format_fx_price(pair, m['prev_low'])}`**"
        )
        if m["setup_alert"]:
            rows.append(f"{line1}\n{line2}\n↳ {m['setup_alert']}")
        else:
            rows.append(f"{line1}\n{line2}")

    return "\n\n".join(rows)


def send_to_discord(webhook_url: str, results: list[dict], total_scanned: int) -> None:
    """Send both Above EMA 50 and Below EMA 50 embeds in one Discord message."""
    if not webhook_url:
        raise ValueError("DISCORD_WEBHOOK_FOREX secret is missing.")

    # Pin pairs with active sweep alerts to the top of each section
    above = sorted(
        [r for r in results if r["is_above"]],
        key=lambda x: (bool(x["setup_alert"]), x["pct_diff"]),
        reverse=True,
    )
    below = sorted(
        [r for r in results if not r["is_above"]],
        key=lambda x: (bool(x["setup_alert"]), -x["pct_diff"]),
        reverse=True,
    )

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
            "text": f"Timeframe: 1D • Current Bar: {as_of_date} • 🆕 = Fresh cross"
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
