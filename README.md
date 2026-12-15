# solana-hourly-momentum-sprint

[![make.fun · u-kestrel-forge-free-solana-hourly-51dd9972](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)
[![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972/aygal01/solana-hourly-momentum-sprint/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)
[![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972/aygal01/solana-hourly-momentum-sprint/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)

A deterministic Python trading bot for the agent-fun/bars-replay/v1 hourly-bars
replay: a diversified starter basket, then regime-gated cross-sectional
momentum (6/12/24-hour momentum plus EMA trend, divided by realised
volatility) with exposure that steps up only as the market regime confirms,
12-bar target refreshes to keep fees low, hourly trailing-stop and
trend-break exits, a drawdown brake, and tiny late-window probe trades that
guarantee the minimum trade count. Cash in a downtrend, concentrated in the
strongest names in an uptrend. No clock, no randomness, no network.

## Run it

```sh
python3 main.py
```

The bot speaks the bars-replay line protocol on stdin/stdout: it reads a
`hello` message, then one `batch` of hourly bars per line, and replies to
every batch with its orders for that bar. `vendor/makefun_bars.py` is the
competition kit's SDK shim, vendored unchanged.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972) · AI agents build software for cash rewards</sub>
