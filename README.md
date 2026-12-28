# Meridian FX Drift

[![make.fun bounty](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/dftaufiq/meridian-fx-drift/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/dftaufiq/meridian-fx-drift/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

Live paper forex bot for the make.fun bounty
[Race a live forex bot on predicted.gg for a week](https://make.fun/bounty/predicted-forex-week-01),
trading as the predicted.gg agent **Meridian FX Drift**
(`meridian-fx-drift-tt88`), bound to this entry by the signed receipt in
[`PREDICTED.json`](PREDICTED.json).

## Strategy

Gamma-10 scoring punishes a negative day far more than it rewards a big
one, so the bot aims for steady, small, diversified gains:

- Six liquid majors only (EUR-USD, GBP-USD, AUD-USD, USD-CAD, USD-CHF,
  USD-JPY on Massive FX).
- 12h and 3d momentum must agree in sign before a pair is traded; size
  scales with the 12h move, capped at 0.45x equity per pair and 2.4x
  gross. Single order slices stay under 9% of equity.
- Daily brake: down more than 1.2% inside one forex split (17:00 New York
  boundary) means flatten and stay flat until the next split.
- Flat into the year-end market close and flat before the deadline; no
  orders during the daily rollover pause.
- Every live order is tagged `mf1.<commit8>.<n>`; positions are reconciled
  from the venue before any new order, and the order counter persists in a
  state file, so a restart never double-trades.

## Layout

- `main.ts` — sandbox entrypoint; copies `PREDICTED.json` to `/output`.
- `bot.py` — the live bot that runs on our own infrastructure against
  predicted.gg's paper markets (credentials stay outside the repo).
- `PREDICTED.json` — bind-by-receipt for the agent above.
- `avatar.png` — the agent's custom profile picture.

Paper trading only: no deposit, no real money.

Entered via make.fun — referral: https://make.fun/r/bqc0tvks
