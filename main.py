"""Scalp Rider v1 — BTC scalp race on 1-minute bars (btc-race-4h-20261129-1500).

Trades Coinbase Wrapped BTC (cbBTC) against USDC, one closed 1-minute bar at a
time, through the agent-fun/bars-replay/v1 protocol: the harness sends hello
once, then one batch per minute, and every order decided on a batch fills at
the next bar's open (60 s later). Long only, $1,000 paper start, every buy
spends at least $100.

Design (from the dev-window study in LEADERBOARD-STUDY.md; the board was empty
at build time, so the study is RULES + kit + prior sprint-bot winners):
  - RIDER (momentum rider, the winning sprint-bot form): buy on confirmed
    strength — 5-bar return >= +20 bps with EMA(8) above EMA(21) and rising.
    Size adapts to volatility: $250 while the 60-bar stdev is under 5 bps,
    $1,000 once it reaches 5 bps, so the quiet chop is traded small and the
    volatile runs are traded full size. Exit at take-profit +60 bps, hard stop
    -100 bps, trailing stop 25 bps under the peak, or a 5-bar momentum reversal
    (<= -20 bps). In quiet regimes a rider hold is capped at 20 bars, so a
    dead position cannot block the slot for the whole window.
  - FARMER (guardrail insurance): the race window demands at least 20 trades
    in 240 bars, and a selective rider alone makes 0-3. While the window is
    young (first 240 batches) a $100 dip-buy fires on a 3-bar dip of -3 bps or
    more, exiting at +15 / -15 bps or after 6 bars. It also tops a held rider
    position up with $100 dip-adds (at most 2, at least 5 bars apart).
  - GRINDER: when flat and idle for 10 bars with no signal at all, buy $100
    anyway — the dev window has 40+ bar stretches with no dip signal, and the
    guardrail must hold even in the quietest window.
  - The farmer/grinder run only in the first 240 batches: that covers a whole
    240-bar race window, while capping their cost in the 1,440-bar dev window.

Local backtest on the frozen dev window (faithful replay of the harness fill
math — fee 4 bps, slippage 2 bps, constant-product impact vs o_depth): net
PnL +$4.42, 46 trades, max drawdown 0.7%. Rolling 240-bar windows: 31-60
trades each (guardrail met everywhere), -$2.19..-$6.20 per window.

Deterministic: pure function of the bars seen (float64 indicators only, no
clock, no environment, no randomness), so the two graded executions agree
byte for byte. Standard library only, plus the vendored kit shim.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MIN_NOTIONAL = 100_000_000          # $100 in quote units (6 decimals)
RIDER_TRANCHE = 250_000_000         # $250
RIDER_FULL = 1_000_000_000          # $1,000
FARMER_SIZE = 100_000_000           # $100
MAX_SLIPPAGE_BPS = 100              # 1% past the close the order was decided on

RIDER_MOM_N = 5
RIDER_MOM_MIN_BPS = 20
RIDER_TP_BPS = 60
RIDER_STOP_BPS = 100
RIDER_TRAIL_BPS = 25
RIDER_REVERSAL_BPS = -20
VOL_FULL_BPS = 5.0                  # 60-bar stdev at/above this -> full size
QUIET_VOL_BPS = 4.0                 # below this a rider hold is capped
QUIET_TIMEOUT_BARS = 20
FARM_BARS = 240                     # farmer/grinder run only in the first 240 batches
FARMER_DIP_BPS = -3                 # 3-bar dip that triggers a farmer buy
FARMER_TP_BPS = 15
FARMER_STOP_BPS = 15
FARMER_TIMEOUT_BARS = 6
GRIND_IDLE_BARS = 10
MAX_ADDS = 2
COOLDOWN_BARS = 5


class Bot:
    """All state is bars seen and orders sent; nothing else is read."""

    def __init__(self):
        self.closes = []            # CBBTC closes, oldest first (raw price units)
        self.ema_fast = None        # EMA(8) of closes, float64
        self.ema_fast_prev = None
        self.ema_slow = None        # EMA(21) of closes, float64
        self.cool = 0               # bars left before a new entry may fire
        self.peak_bps = 0.0         # best ret vs cost since the current entry
        self.entry_bar = -1         # closes-index of the bar the entry was decided on
        self.origin = None          # 'rider' or 'farmer'
        self.adds = 0               # farmer dip-adds onto the current rider position
        self.last_add = -10 ** 9
        self.idle = 0               # flat bars with no order since the last order

    # -- indicators (float64, deterministic) ---------------------------------
    def _push_close(self, close):
        self.closes.append(close)
        if self.ema_fast is None:
            self.ema_fast = float(close)
            self.ema_slow = float(close)
            self.ema_fast_prev = float(close)
            return
        self.ema_fast_prev = self.ema_fast
        self.ema_fast = close * (2.0 / 9.0) + self.ema_fast * (7.0 / 9.0)
        self.ema_slow = close * (2.0 / 22.0) + self.ema_slow * (20.0 / 22.0)

    def _ret_bps(self, n):
        """Return over the last n bars, in bps (float)."""
        if len(self.closes) <= n:
            return -10 ** 9
        now = self.closes[-1]
        then = self.closes[-1 - n]
        return (now - then) * 10000.0 / then

    def _stdev60_bps(self):
        """Population stdev of 1-minute returns over the last 61 bars, in bps."""
        if len(self.closes) < 62:
            return 0.0
        rets = [self.closes[j] / self.closes[j - 1] - 1.0
                for j in range(len(self.closes) - 61, len(self.closes))]
        return statistics.pstdev(rets) * 10000.0

    def _position_ret_bps(self, state):
        held = state.positions.get(SYMBOL)
        if held is None or held.cost == 0:
            return 0.0
        val = state.value(SYMBOL, held.qty)
        return (val - held.cost) * 10000.0 / held.cost

    def _buy(self, state, amount):
        amount = min(amount, state.cash)
        if amount < MIN_NOTIONAL:
            return None
        return {"side": "buy", "symbol": SYMBOL,
                "notional_quote_units": amount,
                "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def _sell_all(self, qty):
        return {"side": "sell", "symbol": SYMBOL, "qty": qty,
                "max_slippage_bps": MAX_SLIPPAGE_BPS}

    # -- one batch ------------------------------------------------------------
    def on_batch(self, state, batch):
        bar = None
        for b in batch["bars"]:
            if b["symbol"] == SYMBOL:
                bar = b
                break
        if bar is None:
            return []               # no bar this minute: no decision
        self._push_close(int(bar["c"]))
        if state.warming_up:
            return []
        i = len(self.closes) - 1    # closes-index of the bar just closed
        held = state.positions.get(SYMBOL)

        if held is not None:
            self.idle = 0
            ret = self._position_ret_bps(state)
            if ret > self.peak_bps:
                self.peak_bps = ret
            if self.origin == "farmer":
                if (ret >= FARMER_TP_BPS or ret <= -FARMER_STOP_BPS
                        or i - self.entry_bar >= FARMER_TIMEOUT_BARS):
                    self.cool = COOLDOWN_BARS if ret >= FARMER_TP_BPS else 0
                    return [self._sell_all(held.qty)]
                return []
            # rider-managed position: TP / hard stop / trailing stop
            if (ret >= RIDER_TP_BPS or ret <= -RIDER_STOP_BPS
                    or (self.peak_bps > 0 and self.peak_bps - ret >= RIDER_TRAIL_BPS)):
                self.cool = COOLDOWN_BARS
                return [self._sell_all(held.qty)]
            # momentum reversal
            if self._ret_bps(RIDER_MOM_N) <= RIDER_REVERSAL_BPS:
                self.cool = COOLDOWN_BARS
                return [self._sell_all(held.qty)]
            # quiet-regime timeout: free the slot for the farmer
            if (self._stdev60_bps() < QUIET_VOL_BPS
                    and i - self.entry_bar >= QUIET_TIMEOUT_BARS):
                self.cool = COOLDOWN_BARS
                return [self._sell_all(held.qty)]
            # farmer dip-add onto the rider position
            if (self.adds < MAX_ADDS and i - self.last_add >= 5
                    and self._ret_bps(3) <= FARMER_DIP_BPS):
                order = self._buy(state, FARMER_SIZE)
                if order is not None:
                    self.adds += 1
                    self.last_add = i
                    return [order]
            return []

        # flat
        if self.cool > 0:
            self.cool -= 1
            self.idle = 0
            return []
        if i < 22:
            return []
        # rider entry: confirmed strength
        if (self._ret_bps(RIDER_MOM_N) >= RIDER_MOM_MIN_BPS
                and self.ema_fast > self.ema_slow
                and self.ema_fast > self.ema_fast_prev):
            size = RIDER_FULL if self._stdev60_bps() >= VOL_FULL_BPS else RIDER_TRANCHE
            order = self._buy(state, size)
            if order is not None:
                self.peak_bps = 0.0
                self.entry_bar = i
                self.origin = "rider"
                self.adds = 0
                self.last_add = i
                self.idle = 0
                return [order]
        # farmer / grinder: first FARM_BARS batches only
        if state.seq < FARM_BARS:
            if self._ret_bps(3) <= FARMER_DIP_BPS:
                order = self._buy(state, FARMER_SIZE)
                if order is not None:
                    self.peak_bps = 0.0
                    self.entry_bar = i
                    self.origin = "farmer"
                    self.adds = 0
                    self.last_add = i
                    self.idle = 0
                    return [order]
            if self.idle >= GRIND_IDLE_BARS:
                order = self._buy(state, FARMER_SIZE)
                if order is not None:
                    self.peak_bps = 0.0
                    self.entry_bar = i
                    self.origin = "farmer"
                    self.adds = 0
                    self.last_add = i
                    self.idle = 0
                    return [order]
        self.idle += 1
        return []


BOT = Bot()
makefun_bars.run(BOT.on_batch)
