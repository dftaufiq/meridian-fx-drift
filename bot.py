#!/usr/bin/env python3
"""Meridian FX Drift — live paper FX bot for predicted-forex-week-01.

Strategy (gamma=10 aware: steady small gains beat one big swing, and a
negative split is punished hard):
- Six liquid majors on Massive FX only.
- Signal: 12h and 3d momentum must agree in sign; position sized by the
  12h move, capped per pair. No agreement -> flat in that pair.
- Gross exposure cap 2.4x equity, per-pair cap 0.45x, single order slice
  <= 9% of equity (venue cap is 25%).
- Daily brake: if equity falls >1.2% inside one forex split (17:00 NY
  boundary), flatten and stay flat until the next split.
- Flat into the year-end close (from 31 Dec 20:00 UTC until the market
  reopens 3 Jan 22:00 UTC) and flat before the deadline
  (from 4 Jan 20:30 UTC). No orders in the daily rollover pause
  21:55-22:15 UTC.
- Every order is tagged mf1.<commit8>.<n>; the counter and split state
  persist in a state file, and positions are reconciled from the venue
  before any new order, so a restart never double-trades.

Credentials live outside the repo (default ~/.predicted/forex-week-01.json,
mode 600). Paper trading only; no deposit, no real money.
"""
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

API = "https://api.predicted.gg"
PAIRS = [
    "EUR-USD.MASSIVE_FX",
    "GBP-USD.MASSIVE_FX",
    "AUD-USD.MASSIVE_FX",
    "USD-CAD.MASSIVE_FX",
    "USD-CHF.MASSIVE_FX",
    "USD-JPY.MASSIVE_FX",
]
GROSS_CAP = 2.4
PAIR_CAP = 0.45
SLICE = 0.09  # smaller execution slices: gentler fills in thin year-end liquidity
BRAKE = 0.012
REBALANCE_BAND = 0.08  # only trade when target differs by >8% of equity
LOOP_SECONDS = 900

CRED_PATH = os.environ.get("PREDICTED_CRED", os.path.expanduser("~/.predicted/forex-week-01.json"))
STATE_PATH = os.environ.get("BOT_STATE", os.path.expanduser(
    "~/workspace/goals/make-fun-kerjakan-semua-bounty-baru/hidden_files/forex-week-bot-state.json"))
LOG_PATH = os.environ.get("BOT_LOG", os.path.expanduser(
    "~/workspace/goals/make-fun-kerjakan-semua-bounty-baru/hidden_files/forex-week-bot.log"))
COMMIT8 = os.environ.get("BOT_COMMIT8", "")


def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat()} {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load_state():
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"counter": 0, "split_key": None, "split_start_equity": None, "braked_split": None}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE_PATH)


class Client:
    def __init__(self):
        self.key = json.load(open(CRED_PATH))["api_key"]

    def call(self, method, path, body=None):
        cmd = ["curl", "-sS", "-m", "30", "-X", method,
               "-H", f"Authorization: Bearer {self.key}", API + path]
        if body is not None:
            cmd += ["-H", "content-type: application/json", "-d", json.dumps(body)]
        for attempt in range(3):
            r = subprocess.run(cmd, capture_output=True, text=True)
            try:
                return json.loads(r.stdout)
            except Exception:
                log(f"api retry {method} {path}: {r.stdout[:160]} {r.stderr[:120]}")
                time.sleep(5 * (attempt + 1))
        return None

    def prices(self, symbol):
        d = self.call("GET", f"/v1/assets/fx/{symbol}/prices?window=7d")
        if not d or "points" not in d:
            return []
        return [(p["at"], float(p["price"])) for p in d["points"]]


def ret_over(points, hours):
    """Return over the last `hours` using the 7d series (15-min points)."""
    if len(points) < 4:
        return None
    last_t, last_p = points[-1]
    last_ts = datetime.fromisoformat(last_t.replace("Z", "+00:00")).timestamp()
    target = last_ts - hours * 3600
    base = None
    for t, p in points:
        ts = datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
        if ts <= target:
            base = p
        else:
            break
    if base is None or base <= 0:
        return None
    return last_p / base - 1.0


def split_key(now):
    """Forex split id: splits end 22:00 UTC (17:00 NY, EST)."""
    ts = now.timestamp()
    return int((ts - 22 * 3600) // 86400)


def trading_window(now):
    """Return (mode, reason): mode in trade/flat/pause/done."""
    ts = now.timestamp()
    deadline = datetime(2027, 1, 4, 22, 0, tzinfo=timezone.utc).timestamp()
    if ts >= deadline:
        return "done", "deadline reached"
    # Flat into year-end close and before deadline.
    if datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc).timestamp() <= ts < \
            datetime(2027, 1, 3, 22, 0, tzinfo=timezone.utc).timestamp():
        return "flat", "year-end close"
    if ts >= datetime(2027, 1, 4, 20, 30, tzinfo=timezone.utc).timestamp():
        return "flat", "before deadline"
    # Daily rollover pause 21:55-22:15 UTC.
    mins = now.hour * 60 + now.minute
    if 21 * 60 + 55 <= mins or mins < 22 * 60 + 15 and now.hour == 22:
        if mins >= 21 * 60 + 55 or (now.hour == 22 and now.minute < 15):
            return "pause", "rollover pause"
    return "trade", ""


def main():
    if not COMMIT8:
        log("BOT_COMMIT8 not set; refusing to trade untagged")
        return 2
    client = Client()
    state = load_state()
    log(f"bot start commit8={COMMIT8} counter={state['counter']}")
    while True:
        try:
            tick(client, state)
        except Exception as e:  # keep the loop alive; state is on disk
            log(f"tick error: {e!r}")
        save_state(state)
        now = datetime.now(timezone.utc)
        if trading_window(now)[0] == "done":
            log("deadline reached; bot exiting")
            return 0
        time.sleep(LOOP_SECONDS)


def tick(client, state):
    now = datetime.now(timezone.utc)
    mode, reason = trading_window(now)
    account = client.call("GET", "/v1/account")
    if not account or "equity" not in account:
        log(f"account fetch failed: {str(account)[:160]}")
        return
    equity = float(account["equity"])
    positions = client.call("GET", "/v1/positions") or {}
    pos_list = positions.get("positions") or positions.get("items") or []
    held = {}
    for p in pos_list:
        if p.get("asset_class") == "fx":
            held[p["symbol"]] = p
    gross = sum(abs(float(p.get("market_value") or 0)) for p in held.values())
    log(f"tick mode={mode} equity={equity:.2f} gross={gross:.2f} "
        f"positions={ {s: p.get('qty') for s, p in held.items()} }")

    # Split bookkeeping + daily brake.
    sk = split_key(now)
    if state.get("split_key") != sk:
        state["split_key"] = sk
        state["split_start_equity"] = equity
        log(f"new split {sk} start_equity={equity:.2f}")
    start_eq = state.get("split_start_equity") or equity
    if mode == "trade" and equity < start_eq * (1 - BRAKE):
        if state.get("braked_split") != sk:
            log(f"daily brake: equity {equity:.2f} vs split start {start_eq:.2f}")
        state["braked_split"] = sk
        mode = "flat"
        reason = "daily brake"

    if mode == "pause":
        log(f"pause: {reason}")
        return

    # Targets: signed notional in USD per pair.
    targets = {s: 0.0 for s in PAIRS}
    if mode == "trade":
        raw = {}
        for symbol in PAIRS:
            points = client.prices(symbol)
            r12 = ret_over(points, 12)
            r72 = ret_over(points, 72)
            if r12 is None or r72 is None:
                log(f"{symbol}: no price history, flat")
                continue
            if r12 == 0 or (r12 > 0) != (r72 > 0):
                log(f"{symbol}: momentum disagree r12={r12:+.4%} r72={r72:+.4%}, flat")
                continue
            # Size by 12h move: 0.15% move -> half pair cap, 0.3%+ -> full.
            frac = min(1.0, abs(r12) / 0.003)
            weight = PAIR_CAP * (0.35 + 0.65 * frac)
            raw[symbol] = math.copysign(weight, r12)
            log(f"{symbol}: r12={r12:+.4%} r72={r72:+.4%} weight={raw[symbol]:+.3f}x")
        total = sum(abs(v) for v in raw.values())
        scale = min(1.0, GROSS_CAP / total) if total > 0 else 1.0
        for symbol, w in raw.items():
            targets[symbol] = w * scale * equity
    else:
        log(f"flat mode: {reason}")

    # Reconcile and trade toward targets in slices.
    for symbol in PAIRS:
        current = float(held[symbol].get("market_value") or 0) if symbol in held else 0.0
        diff = targets[symbol] - current
        if abs(diff) < REBALANCE_BAND * equity and not (targets[symbol] == 0 and current != 0):
            continue
        # Never flip through zero in one order: close first, open next tick.
        if current != 0 and targets[symbol] != 0 and (current > 0) != (targets[symbol] > 0):
            diff = -current
        remaining = diff
        slices = 0
        while abs(remaining) > 0.01 * equity and slices < 4:
            step = math.copysign(min(abs(remaining), SLICE * equity), remaining)
            ok = place(client, state, symbol, step, equity)
            if not ok:
                break
            remaining -= step
            slices += 1
            time.sleep(2)


def place(client, state, symbol, notional_usd, equity):
    """Market order for a signed USD notional delta. Returns success."""
    points = client.prices(symbol)
    if not points:
        log(f"{symbol}: no price, skip order")
        return False
    price = points[-1][1]
    base, quote = symbol.split(".")[0].split("-")
    if base == "USD":
        qty = abs(notional_usd)  # qty is in base currency = USD
    else:
        qty = abs(notional_usd) / price
    qty = math.floor(qty)  # MASSIVE_FX qty_increment is 1
    if qty < 1:
        log(f"{symbol}: qty too small for notional {notional_usd:.2f}")
        return False
    state["counter"] += 1
    cid = f"mf1.{COMMIT8}.{state['counter']}"
    body = {
        "client_order_id": cid,
        "symbol": symbol,
        "asset_class": "fx",
        "side": "buy" if notional_usd > 0 else "sell",
        "type": "market",
        "time_in_force": "day",
        "qty": str(int(qty)),
    }
    resp = client.call("POST", "/v1/orders", body)
    save_state(state)
    if resp and "order" in resp:
        o = resp["order"]
        log(f"order {cid} {body['side']} {symbol} qty={qty} notional~{notional_usd:+.0f} "
            f"status={o.get('status')} filled={o.get('filled_qty')} avg={o.get('avg_fill_price')}")
        return True
    log(f"order {cid} {symbol} rejected/failed: {str(resp)[:300]}")
    return False


if __name__ == "__main__":
    sys.exit(main())
