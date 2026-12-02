"""xStocks ride bot — stocks-race-24h-20261202-0400.

Trades the four tokenized US stocks (NVDAX, QQQX, SPYX, TSLAX) on 1-minute
on-chain bars, long only, $1,000 paper money. One idea: catch the day's real
moves and ride them; never chase noise, never average down, never hold a
loser into the fade.

Entries (one position per symbol, two tranches):
  MOMENTUM — the 30-minute return crossing above +0.40% on an uptick bar.
    A return that merely stays above the line is not chased; only the
    crossing buys. This is the breakout that starts a run.
  DIP-RECOVERY — the close at least 1.60% below its 120-bar high, on an
    uptick bar. A dip with no recovery is not bought; the first green bar
    after the washout is the entry.

Each entry buys half its size at the trigger (20% of equity) and the second
half on the same bar's close if it is still within +0.30% of the first
fill — a scale-in, not a chase. If the price has already run away, the
second half is skipped and the position simply runs smaller.

Exits (per position, integer basis points, no fixed take-profit — the ride
is the profit):
  TRAILING STOP — once the peak is +0.40% above the entry fill, exit when
    the close falls 1.00% below the peak.
  STOP LOSS — the close 2.00% below the entry fill.
  MAX HOLD — 360 bars (6 hours); a stale position is closed.
An exit sells half the position on the trigger bar and the rest on the next
bar, so one round trip is 3–4 filled orders. No new entries in the last
240 bars of the window (a late buy has no time to work), and a symbol rests
30 bars after an exit before it may re-enter.

Bookkeeping note: a fill's fill_bar is the bar's close time in
milliseconds, NOT a bar index, so the entry bar is recorded from the batch
sequence number of the batch that carries the fill (state.seq). Recording
the timestamp there silently disabled the max-hold exit (seq minus a
millisecond timestamp is always negative); the dev grade caught it —
before the fix the bot held two positions to the flatten and scored 15
trades, after it 26 trades and +$16.55.

Everything is integer arithmetic on the harness's raw price ints (price
scale 7), so two executions on the same data produce the same orders. No
wall clock, no environment, no files, no randomness, no network. The bot
only reads the bars and fills the harness sends it; its books are rebuilt
from the fills (client ids carry the tranche), reconciled against the
account the harness reports each batch.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")

# Strategy constants, all in basis points unless noted.
MOM_BPS = 40            # 30-min return crossing above +0.40%
DIP_BPS = 160           # close >= 1.60% below the 120-bar high
HI_BARS = 120           # lookback for the dip high
MOM_BARS = 30           # lookback for the momentum return
SL_BPS = 200            # stop loss from the entry fill
TRAIL_BPS = 100         # trailing stop from the peak close
ARM_BPS = 40            # trailing stop arms once peak is +0.40% over entry
MAX_HOLD = 360          # bars; stale positions are closed
SIZE_BPS = 4000         # target position: 40% of equity, in two halves
COOLDOWN = 30           # bars a symbol rests after an exit
NO_ENTRY_AFTER = 1200   # no new entries in the last 240 bars
T2_ABOVE_BPS = 30       # second tranche only if close within +0.30% of fill
MAX_SLIP_BPS = 100      # max slippage vs the latest close, per order
MIN_NOTIONAL = 1000000  # $1 in quote units (6 decimals)


class Book:
    """One symbol's closes plus its open position, if any."""

    __slots__ = ("closes", "qty", "fill", "peak", "bar", "t1_notional",
                 "t2_pending", "exit_rest", "last_exit")

    def __init__(self):
        self.closes = []
        self.qty = 0
        self.fill = 0
        self.peak = 0
        self.bar = -1
        self.t1_notional = 0
        self.t2_pending = False
        self.exit_rest = 0
        self.last_exit = -10 ** 9


BOOKS = {s: Book() for s in SYMBOLS}
NO_ENTRY_SEQ = NO_ENTRY_AFTER  # plus warmup bars, fixed at hello


def _apply_fills(state, batch):
    """Fold this batch's fills into the books (prices/qty are raw ints)."""
    for f in batch.get("fills") or []:
        if f.get("status") != "filled":
            if isinstance(f.get("client_id"), str) and f["client_id"].startswith("t2-"):
                sym = f.get("symbol")
                if sym in BOOKS:
                    BOOKS[sym].t2_pending = False
            continue
        sym = f.get("symbol")
        if sym not in BOOKS:
            continue
        book = BOOKS[sym]
        qty = int(f["qty"])
        price = int(f["price"])
        if f.get("side") == "buy":
            if book.qty > 0:
                book.fill = (book.qty * book.fill + qty * price) // (book.qty + qty)
                book.qty += qty
            else:
                book.qty = qty
                book.fill = price
                # The fill arrives in the batch of the bar it fills at, so
                # state.seq IS the fill bar's index. f["fill_bar"] is the
                # bar's close time in milliseconds, NOT a bar index — using
                # it here broke the max-hold exit (seq - timestamp < 0).
                book.bar = state.seq
                book.t2_pending = True
            if price > book.peak:
                book.peak = price
        else:
            book.qty -= qty
            if book.qty <= 0:
                book.qty = 0
                book.fill = 0
                book.peak = 0
                book.bar = -1
                book.t1_notional = 0
                book.t2_pending = False
                book.exit_rest = 0
                book.last_exit = state.seq


def _reconcile(state):
    """Trust the harness account: drop books for positions that are gone."""
    held = state.positions
    for sym, book in BOOKS.items():
        if book.qty > 0 and sym not in held:
            book.qty = 0
            book.fill = 0
            book.peak = 0
            book.bar = -1
            book.t1_notional = 0
            book.t2_pending = False
            book.exit_rest = 0
            book.last_exit = state.seq


def _decide(state):
    orders = []
    if state.warming_up:
        return orders
    for sym in SYMBOLS:
        book = BOOKS[sym]
        close = state.close(sym)
        if close is None:
            continue
        if book.qty > 0:
            # Finish yesterday's exit first: sell the rest, unconditionally.
            if book.exit_rest > 0:
                rest = min(book.exit_rest, book.qty)
                orders.append({"side": "sell", "symbol": sym, "qty": rest,
                               "max_slippage_bps": MAX_SLIP_BPS,
                               "client_id": "x2-%s-%d" % (sym, state.seq)})
                book.exit_rest = 0
                continue
            # Second tranche, only on the bar the first fill arrived.
            if book.t2_pending:
                book.t2_pending = False
                if close * 10000 <= book.fill * (10000 + T2_ABOVE_BPS):
                    spend = min(book.t1_notional, state.weight_room(sym), state.cash)
                    if spend >= MIN_NOTIONAL:
                        orders.append({"side": "buy", "symbol": sym,
                                       "notional_quote_units": spend,
                                       "max_slippage_bps": MAX_SLIP_BPS,
                                       "client_id": "t2-%s-%d" % (sym, state.seq)})
            # Exits: stop loss, trailing stop (armed), max hold.
            if close * 10000 <= book.fill * (10000 - SL_BPS):
                stop = True
            elif (book.peak * 10000 >= book.fill * (10000 + ARM_BPS)
                    and close * 10000 <= book.peak * (10000 - TRAIL_BPS)):
                stop = True
            elif state.seq - book.bar >= MAX_HOLD:
                stop = True
            else:
                stop = False
            if stop:
                half = book.qty // 2
                if half <= 0:
                    half = book.qty
                orders.append({"side": "sell", "symbol": sym, "qty": half,
                               "max_slippage_bps": MAX_SLIP_BPS,
                               "client_id": "x1-%s-%d" % (sym, state.seq)})
                book.exit_rest = book.qty - half
        else:
            if state.seq >= NO_ENTRY_SEQ:
                continue
            if state.seq - book.last_exit < COOLDOWN:
                continue
            closes = book.closes
            if len(closes) < HI_BARS + 1:
                continue
            fire = False
            if len(closes) >= MOM_BARS + 1:
                now30 = closes[-1] * 10000 >= closes[-1 - MOM_BARS] * (10000 + MOM_BPS)
                was30 = closes[-2] * 10000 < closes[-2 - MOM_BARS] * (10000 + MOM_BPS)
                if now30 and was30 and closes[-1] > closes[-2]:
                    fire = True
            if not fire:
                hi = max(closes[-HI_BARS - 1:-1])
                if (closes[-1] * 10000 <= hi * (10000 - DIP_BPS)
                        and closes[-1] > closes[-2]):
                    fire = True
            if fire:
                half_size = state.equity * SIZE_BPS // 2 // 10000
                spend = min(half_size, state.weight_room(sym), state.cash)
                if spend >= MIN_NOTIONAL:
                    orders.append({"side": "buy", "symbol": sym,
                                   "notional_quote_units": spend,
                                   "max_slippage_bps": MAX_SLIP_BPS,
                                   "client_id": "b1-%s-%d" % (sym, state.seq)})
                    book.t1_notional = spend
    return orders


def on_batch(state, batch):
    _apply_fills(state, batch)
    _reconcile(state)
    for bar in batch.get("bars") or []:
        sym = bar.get("symbol")
        if sym in BOOKS:
            BOOKS[sym].closes.append(int(bar["c"]))
            book = BOOKS[sym]
            if book.qty > 0 and int(bar["c"]) > book.peak:
                book.peak = int(bar["c"])
    return _decide(state)


def on_hello(state):
    global NO_ENTRY_SEQ
    NO_ENTRY_SEQ = state.warmup_bars + NO_ENTRY_AFTER


makefun_bars.run(on_batch, on_hello=on_hello)
