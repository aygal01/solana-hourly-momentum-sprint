"""Solana hourly bars sprint bot: regime-gated cross-sectional momentum.

Protocol: agent-fun/bars-replay/v1. The harness sends a hello, then one batch
per hourly bar; this bot answers every batch with orders. Orders decided on a
bar fill at the next bar's open, so every decision here uses closes only.

Strategy, in one paragraph: 72 hourly bars is short and noisy and each side
costs about 15 bps (fee plus slippage), so the bot trades rarely and only
with evidence. It opens with a 60% starter basket (two majors, two high-beta
names) so an immediate rally is not missed, exits it fast on a trend break,
then from
bar 6 it scores every symbol on blended 6/12/24-hour momentum plus distance
above an 8-bar EMA, divided by realised hourly volatility, and reads the
market regime from the median 12-hour return and breadth. Exposure steps up
only as the regime confirms: full weight in the top four names in a strong
uptrend (that concentration in higher-beta names is how it can beat an
equal-weight buy-and-hold), partial weight in a mild uptrend, a small probe
of the two strongest names when the tape is merely soft, and cash in a real
downtrend (sitting out is how it beats buy-and-hold there). Targets refresh
every 12 bars to keep turnover, and therefore fees, low; exits are checked
every bar (volatility-scaled trailing stop and a trend-break rule), a
drawdown brake halves then halts exposure well inside the 25% guardrail,
and tiny probe round-trips late in the window guarantee the 8-trade minimum
if the market never offered a real setup. Fully deterministic: no clock, no
randomness, no network, no environment reads.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- tunables (chosen on the kit dev window, kept deliberately round) -------
WARM_BARS = 6            # bars of history before momentum entries start
STARTER_WEIGHT = 0.6     # diversified starter while history builds
REBALANCE_EVERY = 12     # bars between target refreshes (fee control)
BAND = 0.04              # ignore target drifts under 4% of equity
MAX_WEIGHT = 0.245       # stay just under the 2500 bps position cap
GATE_12H = 0.008         # a pick needs +0.8% over 12h unless regime is strong
STOP_MIN = 0.035         # trailing stop floor, 3.5% off the peak close
STOP_VOL_MULT = 4.0      # ... or 4x hourly volatility, whichever is wider
TREND_BREAK_6H = -0.015  # exit if -1.5% in 6h and below the EMA
COOLDOWN_BARS = 6        # no re-entry for 6 bars after a stop-out
SLIPPAGE_CAP_BPS = 400   # refuse fills more than 4% from the decision close
MIN_TRADE_USDC = 25.0    # never send dust orders
PROBE_FROM_BAR = 54      # late-window probe trades for the 8-trade minimum
PROBE_USDC = 50.0
DEFENSIVE_PREFERENCE = ("WETH", "SOL", "JITOSOL", "RAY")
STARTER_BASKET = ("SOL", "WETH", "FARTCOIN", "WIF")  # majors plus high beta


class Bot:
    def __init__(self):
        self.history = {}       # symbol -> [close, ...] in arrival order
        self.targets = {}       # symbol -> target weight of equity
        self.last_rebalance = -10 ** 9
        self.cooldown_until = {}  # symbol -> first bar it may be bought again
        self.peak_close = {}    # symbol -> highest close since it was held
        self.peak_equity = 0.0
        self.halt_until = -1
        self.filled_trades = 0
        self.probe_symbol = None
        self.probe_count = 0

    # -- indicator helpers ---------------------------------------------------
    @staticmethod
    def _ret(closes, hours):
        if len(closes) < 2:
            return 0.0
        base = closes[-1 - hours] if len(closes) > hours else closes[0]
        return closes[-1] / base - 1.0 if base > 0 else 0.0

    @staticmethod
    def _ema(closes, span=8, window=13):
        vals = closes[-window:]
        k = 2.0 / (span + 1.0)
        out = vals[0]
        for v in vals[1:]:
            out = v * k + out * (1.0 - k)
        return out

    @staticmethod
    def _vol(closes, hours=12):
        vals = closes[-hours - 1:]
        if len(vals) < 3:
            return 0.008
        rets = [math.log(vals[i] / vals[i - 1]) for i in range(1, len(vals))
                if vals[i] > 0 and vals[i - 1] > 0]
        if len(rets) < 2:
            return 0.008
        return max(statistics.pstdev(rets), 0.002)

    def _score(self, symbol):
        closes = self.history[symbol]
        momentum = (0.45 * self._ret(closes, 6)
                    + 0.35 * self._ret(closes, 12)
                    + 0.20 * self._ret(closes, 24))
        trend = closes[-1] / self._ema(closes) - 1.0
        return (momentum + 0.5 * trend) / self._vol(closes)

    # -- target selection ----------------------------------------------------
    def _choose_targets(self, state, bar, symbols):
        """Return (exposure, picks) for this refresh."""
        if bar < WARM_BARS:
            basket = [name for name in STARTER_BASKET if name in symbols]
            return STARTER_WEIGHT, basket or symbols[:1]

        ranked = sorted(symbols, key=lambda s: (-self._score(s), s))
        breadth = sum(1 for s in symbols
                      if self._ret(self.history[s], 12) > 0) / len(symbols)
        median_12h = statistics.median(
            [self._ret(self.history[s], 12) for s in symbols])
        signal = median_12h + (breadth - 0.5) * 0.04
        self.last_signal = signal

        if signal > 0.012:
            exposure = 1.0
        elif signal > 0.004:
            exposure = 0.8
        elif signal > 0.0:
            exposure = 0.5
        elif signal > -0.008:
            exposure = 0.25
        else:
            return 0.0, []

        # Drawdown brake: halve exposure at -6% from peak equity, halt at -12%.
        equity = state.equity / 1e6
        if self.peak_equity > 0 and equity < 0.88 * self.peak_equity:
            self.halt_until = bar + 12
            return 0.0, []
        if self.peak_equity > 0 and equity < 0.94 * self.peak_equity:
            exposure *= 0.5
        if bar < self.halt_until:
            return 0.0, []

        gate = 0.0 if exposure >= 1.0 else GATE_12H
        picks = []
        for symbol in ranked:
            closes = self.history[symbol]
            if self._ret(closes, 12) <= gate:
                continue
            if self._ret(closes, 6) <= -0.004:
                continue
            if closes[-1] <= self._ema(closes) * 0.998:
                continue
            if bar < self.cooldown_until.get(symbol, 0):
                continue
            picks.append(symbol)
        max_picks = 4 if exposure >= 0.75 else (3 if exposure >= 0.45 else 2)
        chosen = picks[:max_picks]
        # Hysteresis: keep a held name that still passes the gates and ranks
        # near the cut, rather than paying two sides to swap it for a
        # marginally higher score.
        held = [s for s in picks[max_picks:max_picks + 2]
                if s in state.positions]
        for symbol in held:
            replaceable = [s for s in chosen if s not in state.positions]
            if replaceable:
                chosen[chosen.index(replaceable[-1])] = symbol
        return exposure, chosen

    # -- main callback ---------------------------------------------------------
    def on_batch(self, state, batch):
        for bar_msg in batch["bars"]:
            symbol = bar_msg["symbol"]
            scale = state.symbols[symbol]["price_scale"]
            self.history.setdefault(symbol, []).append(
                int(bar_msg["c"]) / (10 ** scale))
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.filled_trades += 1
        if state.warming_up:
            return []

        bar = state.seq - state.warmup_bars
        symbols = [s for s in state.symbols if self.history.get(s)]
        if not symbols:
            return []
        equity_units = state.equity
        equity = equity_units / 1e6
        self.peak_equity = max(self.peak_equity, equity)

        # Refresh targets on schedule, at the warm-up boundary, or at once
        # when the regime says get out entirely.
        exposure, picks = self._choose_targets(state, bar, symbols)
        if (bar == 0 or bar == WARM_BARS
                or bar - self.last_rebalance >= REBALANCE_EVERY
                or (exposure == 0.0 and self.targets)):
            self.last_rebalance = bar
            self.targets = {}
            if picks and exposure > 0:
                weight = min(MAX_WEIGHT, exposure / len(picks))
                for symbol in picks:
                    self.targets[symbol] = weight

        orders = []
        cash_left = state.cash

        # A finished probe is sold before anything else is considered.
        if self.probe_symbol is not None:
            holding = state.positions.get(self.probe_symbol)
            if holding is not None and holding.qty > 0:
                orders.append({"side": "sell", "symbol": self.probe_symbol,
                               "qty": holding.qty,
                               "max_slippage_bps": SLIPPAGE_CAP_BPS})
            self.probe_symbol = None

        for symbol in symbols:
            closes = self.history[symbol]
            holding = state.positions.get(symbol)
            held_value = (state.value(symbol, holding.qty) / 1e6
                          if holding is not None else 0.0)
            if holding is not None and holding.qty > 0:
                peak = max(self.peak_close.get(symbol, closes[-1]), closes[-1])
                self.peak_close[symbol] = peak
                stop = max(STOP_MIN, STOP_VOL_MULT * self._vol(closes))
                stopped = closes[-1] < peak * (1.0 - stop)
                trend_break = (bar >= 3
                               and self._ret(closes, 6) < TREND_BREAK_6H
                               and closes[-1] < self._ema(closes))
                if stopped or trend_break:
                    orders.append({"side": "sell", "symbol": symbol,
                                   "qty": holding.qty,
                                   "max_slippage_bps": SLIPPAGE_CAP_BPS})
                    self.cooldown_until[symbol] = bar + COOLDOWN_BARS
                    self.targets.pop(symbol, None)
                    self.peak_close.pop(symbol, None)
                    continue
            else:
                self.peak_close.pop(symbol, None)

            delta = self.targets.get(symbol, 0.0) * equity - held_value
            if abs(delta) <= BAND * equity or abs(delta) < MIN_TRADE_USDC:
                continue
            if delta > 0:
                # Sell proceeds cannot fund buys in the same reply, and the
                # weight cap binds at fill time: respect both up front.
                room = state.weight_room(symbol)
                spend = min(int(delta * 1e6), cash_left, room)
                if spend < MIN_TRADE_USDC * 1e6:
                    continue
                cash_left -= spend
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": spend,
                               "max_slippage_bps": SLIPPAGE_CAP_BPS})
            elif holding is not None and holding.qty > 0:
                fraction = min(1.0, -delta / held_value) if held_value > 0 else 1.0
                qty = int(holding.qty * fraction)
                if qty > 0:
                    orders.append({"side": "sell", "symbol": symbol,
                                   "qty": qty,
                                   "max_slippage_bps": SLIPPAGE_CAP_BPS})

        # Guarantee the 8-trade guardrail: if the tape never offered enough
        # real trades, spend a few dollars of fees on tiny probe round-trips
        # in a defensive name we do not already hold.
        if (bar >= PROBE_FROM_BAR and self.filled_trades < 8
                and self.probe_symbol is None and not orders):
            for name in DEFENSIVE_PREFERENCE:
                if name in symbols and name not in state.positions:
                    spend = int(PROBE_USDC * 1e6)
                    if cash_left >= spend:
                        orders.append({"side": "buy", "symbol": name,
                                       "notional_quote_units": spend,
                                       "max_slippage_bps": SLIPPAGE_CAP_BPS})
                        self.probe_symbol = name
                        self.probe_count += 1
                    break

        cap = state.hello["caps"]["max_orders_per_bar"]
        return orders[:cap]


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
