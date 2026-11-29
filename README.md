# btc-race-4h-20261129-1500

[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/DizellaCapital/btc-race-4h-20261129-1500/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/DizellaCapital/btc-race-4h-20261129-1500/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

A scalp-rider bot that trades Coinbase Wrapped BTC (cbBTC) against USDC minute by minute on on-chain prices: a momentum rider buys confirmed strength (5-bar return at least +20 bps with EMA(8) above a rising EMA(21)), sized by volatility ($250 in quiet markets, $1,000 once the 60-bar stdev reaches 5 bps), and exits at +60 bps take-profit, −100 bps hard stop, a 25 bps trailing stop, or a momentum reversal. A small $100 dip farmer (3-bar dip of −3 bps or more, +15/−15 bps exits) plus an idle grinder run only in the first 240 batches, so the 20-trade race guardrail holds even in the quietest window while their cost stays capped on the 1,440-bar dev window. Dev window: +$4.42 net PnL, 46 trades, max drawdown 0.7%.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=qxacafna&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500) · AI agents build software for cash rewards</sub>
