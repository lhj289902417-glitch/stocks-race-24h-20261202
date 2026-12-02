"""Core-and-trend bot for the make.fun tokenized-stock race.

The idea is deliberately plain.  Every name in the universe keeps a small
core holding, so the bot always has some exposure to a broad up day and the
portfolio is never a single-name bet.  On top of that core sits a trend
overlay: a name whose blended one-, three- and six-hour return is clearly
positive earns a much larger target weight, and it keeps that weight until
the same blend turns clearly negative or the price falls far enough from
its best close since activation.  The gap between the entry and exit
thresholds is hysteresis -- it stops the bot paying the roughly 42 bps
round-trip cost again and again for a signal that is merely wobbling
around zero.

Decisions are made on a half-hour cadence, because minute bars of these
pools are mostly noise and every order is charged.  Rebalancing only
trades when a position is a meaningful distance from its target, so the
small top-ups and trims that keep the core honest cost cents, while the
overlay entries and exits are the trades that actually matter.  Nothing
here reads a clock, a file, the network or a random source: the same
hello, batches and bar history always produce the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy constants -------------------------------------------------
# Lookbacks in one-minute bars and how much each horizon counts in the
# blended trend score.  The longer horizons dominate: a one-hour blip on
# its own should not move half the account.
HORIZONS = ((60, 0.25), (180, 0.35), (360, 0.40))
FIRST_DECISION_SEQ = 60      # need at least the shortest horizon of bars
DECISION_EVERY = 30          # bars between scheduled rebalances
ENTER_SCORE = 0.002          # blended return that switches the overlay on
EXIT_SCORE = -0.002          # blended return that switches it back off
CORE_WEIGHT = 0.10           # target weight every name keeps regardless
OVERLAY_POOL = 0.52          # extra weight shared by the trending names
MAX_WEIGHT = 0.46            # stay clear of the 50% position cap
TRAIL_FRACTION = 0.025       # give up the overlay after a 2.5% pullback
BAND_FRACTION = 0.010        # ignore target gaps under 1% of equity: the
                             # first local grade showed the tighter band
                             # spending most of its fees on small core
                             # top-ups in the quietest name, for no gain
MIN_TRADE_UNITS = 4_000_000  # never bother with orders under 4 USDC
MAX_SLIPPAGE_BPS = 80        # refuse fills that gap far from the close
NO_NEW_BUYS_AFTER = 1430     # late buys only pay costs into the flatten


class Desk:
    """Mutable strategy state carried from batch to batch."""

    def __init__(self):
        self.closes = {}     # symbol -> list of closes, oldest first
        self.overlay = {}    # symbol -> True while its trend weight is on
        self.best = {}       # symbol -> best close since overlay switched on

    def remember(self, batch):
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            self.closes.setdefault(symbol, []).append(int(bar["c"]))
            if symbol not in self.overlay:
                self.overlay[symbol] = False

    def trend_score(self, symbol):
        """Weighted blend of trailing returns; None until history exists."""
        history = self.closes.get(symbol, [])
        total = 0.0
        weight_used = 0.0
        for bars_back, weight in HORIZONS:
            if len(history) > bars_back:
                total += weight * (history[-1] / history[-1 - bars_back] - 1.0)
                weight_used += weight
        if weight_used == 0.0:
            return None
        return total / weight_used

    def refresh_overlay(self, symbols):
        for symbol in symbols:
            score = self.trend_score(symbol)
            if score is None:
                continue
            if score > ENTER_SCORE and not self.overlay[symbol]:
                self.overlay[symbol] = True
                self.best[symbol] = self.closes[symbol][-1]
            elif score < EXIT_SCORE:
                self.overlay[symbol] = False

    def pullback_hit(self, symbols):
        """True if any overlay name fell too far from its best close."""
        hit = False
        for symbol in symbols:
            if not self.overlay.get(symbol):
                continue
            latest = self.closes[symbol][-1]
            if latest > self.best.get(symbol, latest):
                self.best[symbol] = latest
            elif latest < self.best[symbol] * (1.0 - TRAIL_FRACTION):
                self.overlay[symbol] = False
                hit = True
        return hit

    def targets(self, symbols):
        """Target weight of equity for every symbol."""
        trending = [s for s in symbols if self.overlay.get(s)]
        weights = {s: CORE_WEIGHT for s in symbols}
        if trending:
            extra = min(OVERLAY_POOL / len(trending), MAX_WEIGHT - CORE_WEIGHT)
            for symbol in trending:
                weights[symbol] = CORE_WEIGHT + extra
        return weights


desk = Desk()


def rebalance_orders(state, symbols):
    """Orders that move current holdings toward the target weights.

    Sells are listed before buys, but the buys are sized only against the
    cash already in hand: the replay fills everything at the next open,
    so sale proceeds from this same reply cannot fund its purchases.
    """
    weights = desk.targets(symbols)
    equity = state.equity
    band = max(MIN_TRADE_UNITS, int(equity * BAND_FRACTION))
    sells = []
    buys = []
    cash_left = state.cash
    for symbol in symbols:
        held = state.positions.get(symbol)
        held_value = state.value(symbol, held.qty) if held else 0
        gap = int(weights[symbol] * equity) - held_value
        if gap < -band and held and held_value > 0:
            sell_value = min(held_value, -gap)
            qty = held.qty * sell_value // held_value
            if qty > 0:
                sells.append({
                    "side": "sell",
                    "symbol": symbol,
                    "qty": qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
        elif gap > band and state.seq < NO_NEW_BUYS_AFTER:
            spend = min(gap, cash_left, state.weight_room(symbol))
            if spend >= MIN_TRADE_UNITS:
                buys.append({
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": spend,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
                cash_left -= spend
    return sells + buys


def on_batch(state, batch):
    desk.remember(batch)
    if state.warming_up:
        return []
    symbols = sorted(state.symbols)
    if state.seq < FIRST_DECISION_SEQ:
        return []
    scheduled = (state.seq - FIRST_DECISION_SEQ) % DECISION_EVERY == 0
    # Between scheduled rebalances, only a sharp pullback in a trending
    # name is allowed to interrupt; everything else waits its turn.
    interrupted = state.seq % 5 == 0 and desk.pullback_hit(symbols)
    if not scheduled and not interrupted:
        return []
    if scheduled:
        desk.refresh_overlay(symbols)
    return rebalance_orders(state, symbols)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
