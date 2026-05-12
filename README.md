# Crypto Signal Monitor

GitHub Actions crypto entry-signal monitor. It runs every hour and sends a Telegram alert only when an actionable signal appears.

## What It Checks

- BTC, ETH, SOL, BNB
- Daily CoinGecko price history
- SMA 20/50/200
- RSI 14
- MACD
- 90-day volatility

## Alert Conditions

Telegram is sent only when one of these is true:

- A coin has `BUY`
- BTC score is `>= 8`
- Suggested position is `>= 15%`

If no signal appears, the workflow stays quiet.

## Required GitHub Secrets

Add these in GitHub repo settings:

`Settings -> Secrets and variables -> Actions -> New repository secret`

Required names:

```text
TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID
```

Do not commit `.env` or bot tokens into the repo.

## Manual Run

Go to:

`Actions -> Crypto Signal Monitor -> Run workflow`

## Risk Rules

- Spot only
- No leverage
- Conservative alerting
- Suggested stop: 6%
- Suggested trailing stop: 8%

This is a signal monitor, not a guarantee of profit.
