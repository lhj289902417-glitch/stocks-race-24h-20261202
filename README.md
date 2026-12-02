# Core-and-Trend Stock Race Bot

![make.fun competition](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)
![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/lhj289902417-glitch/stocks-race-24h-20261202/rank.svg)
![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/lhj289902417-glitch/stocks-race-24h-20261202/reward.svg)

An entry for the 24-hour tokenized-stock trading race on
[make.fun](https://make.fun), trading NVDAX, QQQX, SPYX and TSLAX with
paper money only, one minute bar at a time.

## How it trades

The bot keeps two layers of exposure:

- **A small core in every name.** Each of the four assets has a standing
  target weight, so the portfolio always participates in a broad move and
  is never a single-name bet.
- **A trend overlay.** Every half hour each asset is scored on a blend of
  its trailing one-, three- and six-hour returns, with the longer horizons
  weighted most. A name whose score is clearly positive earns a much
  larger target weight, shared among whichever names are trending and
  capped well under the per-position limit. The overlay switches off when
  the score turns clearly negative, or sooner if the price pulls back
  sharply from its best close since the overlay switched on.

The entry and exit thresholds are deliberately separated. A full-size
round trip in this replay costs roughly 42 basis points in fees, slippage
and price impact, so a signal wobbling around zero must not be allowed to
churn the account. For the same reason decisions happen on a half-hour
cadence rather than every bar, and rebalancing ignores gaps between the
current and target weight that are too small to be worth an order.

Buys are sized only against cash already in hand, never against the
proceeds of sells in the same reply, and every order carries a slippage
limit measured from the latest close so a gapping open cannot fill at a
price the strategy never agreed to. No new buys are opened in the last
minutes of the window, where they would only pay costs into the final
flatten.

## Running it

The bot speaks the `agent-fun/bars-replay/v1` protocol: it reads a hello
message and then one batch of bars per minute as newline-delimited JSON on
stdin, and answers each batch with its orders on stdout. It is plain
Python 3.13 standard library, deterministic, and reads no clock, file,
network or random source.

```sh
python3 -P -s main.py
```

`vendor/makefun_bars.py` is the protocol shim from the competition kit,
copied unchanged; `main.py` holds the strategy itself.

## License

MIT. See [LICENSE](LICENSE).
