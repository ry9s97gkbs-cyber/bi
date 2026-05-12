#!/usr/bin/env python3
"""GitHub Actions friendly crypto signal monitor.

No third-party dependencies. Sends Telegram only when an actionable signal
appears. Secrets are read from TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
"""

from __future__ import annotations

import json
import math
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Sequence, Tuple


COINGECKO = "https://api.coingecko.com/api/v3/coins/{coin}/market_chart"
TELEGRAM = "https://api.telegram.org/bot{token}/sendMessage"
COINS = ["bitcoin", "ethereum", "solana", "binancecoin"]


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "crypto-monitor/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_prices(coin: str, days: int = 365) -> List[float]:
    params = urllib.parse.urlencode({"vs_currency": "usd", "days": days, "interval": "daily"})
    url = COINGECKO.format(coin=urllib.parse.quote(coin)) + "?" + params
    payload = fetch_json(url)
    prices = [float(item[1]) for item in payload.get("prices", []) if len(item) >= 2]
    if len(prices) < 220:
        raise RuntimeError(f"{coin}: insufficient history")
    return prices


def mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def sma(values: Sequence[float], window: int) -> Optional[float]:
    return mean(values[-window:]) if len(values) >= window else None


def returns(prices: Sequence[float]) -> List[float]:
    return [after / before - 1.0 for before, after in zip(prices, prices[1:]) if before > 0]


def rsi(prices: Sequence[float], window: int = 14) -> Optional[float]:
    if len(prices) <= window:
        return None
    changes = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [max(change, 0.0) for change in changes[-window:]]
    losses = [abs(min(change, 0.0)) for change in changes[-window:]]
    avg_gain = mean(gains) or 0.0
    avg_loss = mean(losses) or 0.0
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def ema(values: Sequence[float], window: int) -> Optional[float]:
    if len(values) < window:
        return None
    current = mean(values[:window])
    if current is None:
        return None
    multiplier = 2.0 / (window + 1.0)
    for value in values[window:]:
        current = (value - current) * multiplier + current
    return current


def macd(prices: Sequence[float]) -> Tuple[Optional[float], Optional[float]]:
    if len(prices) < 35:
        return None, None
    ema12 = [ema(prices[:i], 12) for i in range(12, len(prices) + 1)]
    ema26 = [ema(prices[:i], 26) for i in range(26, len(prices) + 1)]
    ema12 = [value for value in ema12 if value is not None]
    ema26 = [value for value in ema26 if value is not None]
    size = min(len(ema12), len(ema26))
    if size < 9:
        return None, None
    line = [a - b for a, b in zip(ema12[-size:], ema26[-size:])]
    return line[-1], ema(line, 9)


def pct_change(prices: Sequence[float], days: int) -> Optional[float]:
    if len(prices) <= days or prices[-days - 1] == 0:
        return None
    return (prices[-1] / prices[-days - 1] - 1.0) * 100.0


def volatility(prices: Sequence[float], lookback: int = 90) -> Optional[float]:
    sample = returns(prices)[-lookback:]
    if len(sample) < 2:
        return None
    return statistics.stdev(sample) * math.sqrt(365.0) * 100.0


def score_coin(prices: Sequence[float]) -> Dict[str, object]:
    price = prices[-1]
    sma20 = sma(prices, 20)
    sma50 = sma(prices, 50)
    sma200 = sma(prices, 200)
    current_rsi = rsi(prices)
    macd_line, macd_signal = macd(prices)
    vol = volatility(prices)
    score = 5.0
    reasons: List[str] = []

    if sma20 and sma50 and price > sma20 > sma50:
        score += 1.0
        reasons.append("short trend bullish")
    if sma200 and price > sma200:
        score += 0.8
        reasons.append("above 200D")
    elif sma200:
        score -= 0.8
        reasons.append("below 200D")
    if current_rsi is not None:
        if current_rsi >= 75:
            score -= 0.9
            reasons.append("RSI overheated")
        elif current_rsi >= 70:
            score -= 0.3
            reasons.append("RSI warm")
        elif current_rsi >= 60:
            score += 0.4
            reasons.append("RSI strong")
    if macd_line is not None and macd_signal is not None:
        if macd_line > macd_signal:
            score += 0.5
            reasons.append("MACD bullish")
        else:
            score -= 0.5
            reasons.append("MACD weak")
    if vol is not None:
        if vol > 60:
            score -= 0.5
            reasons.append("high volatility")
        else:
            score += 0.2
            reasons.append("volatility manageable")

    final_score = max(1, min(10, int(round(score))))
    action = "BUY" if final_score >= 8 and current_rsi is not None and current_rsi < 75 else "WATCH" if final_score >= 6 else "WAIT"
    position = 15 if action == "BUY" else 0
    return {
        "price": price,
        "score": final_score,
        "action": action,
        "position": position,
        "rsi": current_rsi,
        "change_30d": pct_change(prices, 30),
        "change_90d": pct_change(prices, 90),
        "volatility": vol,
        "reasons": reasons,
    }


def fmt_pct(value: Optional[float]) -> str:
    if value is None:
        return "N/A"
    return f"{value:+.2f}%"


def build_message(results: Dict[str, Dict[str, object]]) -> Optional[str]:
    triggered = {
        coin: data
        for coin, data in results.items()
        if data["action"] == "BUY" or (coin == "bitcoin" and data["score"] >= 8) or data["position"] >= 15
    }
    if not triggered:
        return None
    lines = ["<b>Crypto Entry Alert</b>", ""]
    for coin, data in triggered.items():
        lines.extend(
            [
                f"<b>{coin.upper()}</b>",
                f"Signal: {data['action']} | Score: {data['score']}/10 | Position: {data['position']}%",
                f"Price: {data['price']:,.2f} USD",
                f"30D: {fmt_pct(data['change_30d'])} | 90D: {fmt_pct(data['change_90d'])}",
                f"RSI: {data['rsi']:.2f} | Vol90: {fmt_pct(data['volatility'])}",
                "Risk: spot only, no leverage, stop 6%, trailing stop 8%",
                "Reasons: " + ", ".join(data["reasons"][:5]),
                "",
            ]
        )
    return "\n".join(lines).strip()


def send_telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID GitHub Secrets")
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "HTML"}).encode()
    request = urllib.request.Request(TELEGRAM.format(token=token), data=payload, method="POST")
    with urllib.request.urlopen(request, timeout=25) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not body.get("ok"):
        raise RuntimeError(f"Telegram API failed: {body}")


def main() -> int:
    results: Dict[str, Dict[str, object]] = {}
    for coin in COINS:
        try:
            results[coin] = score_coin(fetch_prices(coin))
            time.sleep(2)
        except Exception as exc:
            print(f"Warning: skipped {coin}: {exc}", file=sys.stderr)
            time.sleep(2)
    message = build_message(results)
    if not message:
        print("No actionable crypto signal.")
        return 0
    print(message)
    send_telegram(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())