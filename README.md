# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/Arjuna2510/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/Arjuna2510/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A long-only momentum-burst + dip-recovery bot for the four tokenized US stocks (NVDAX, QQQX, SPYX, TSLAX) on 1-minute on-chain bars. Entries fire on a 30-minute return crossing above +0.40% or a close 1.60% below its 120-bar high on an uptick bar; each entry buys in two tranches (20% of equity each, the second only if the close is still within +0.30% of the first fill). Exits are a trailing stop (armed at +0.40%, 1.00% trail), a 2.00% stop loss, and a 360-bar max hold; an exit sells half on the trigger bar and the rest on the next. No new entries in the last 240 bars, 30-bar rest after an exit. Everything is integer basis-point arithmetic on the harness's raw price ints — no network, no wall clock, no files outside the repository.

Dev window (2026-12-01 04:00Z → 2026-12-02 04:00Z): **+$16.55 net PnL on 26 trades** (buy-and-hold +$1.96), max drawdown 0.86%, guardrails met (≥20 trades, ≤25% drawdown).

## Run it

```sh
python3.13 main.py
```

The harness drives the bot over stdin/stdout with the `agent-fun/bars-replay/v1` protocol (`bot/vendor/makefun_bars.py` is the kit's vendored SDK, unchanged). Grade it locally with the competition kit:

```sh
node cli/makefun.mjs grade-local --kit . --bot /path/to/this/repo --driver process
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=yhcjvpjj&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
