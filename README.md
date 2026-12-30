# Fibo short signals

Scans Nifty 500 for the fibo short setup (from the TCS weekly study) on 15-minute, hourly, daily and weekly
candles. New SHORT signals go to Telegram with a chart, and a phone page lists signals, setups on the way
and past signals.

## The rules it uses
1. **Top (T):** a candle high with no higher high in the 50 candles before it.
2. **First retracement (R1):** the lowest low in the 15 candles after the top. The next 3 candles must not
   go below it (price has bounced), and no candle may go above the top.
3. **Fib 1** from the top, with its **0.618 level on R1**. Its **level 0 is the target**:
   `target = T − (T − R1) ÷ 0.382`
4. Price falls into the **target band**: the end point of fib 1's dotted line (level 0), plus or minus a % of
   that price: **weekly ±2%, daily ±1.5%, hourly ±1%, 15 min ±0.5%**. No candle may go above the top first.
5. **L2:** the low made in the target band, confirmed by 2 candles without a lower low.
   If price makes a lower low later, L2 moves down. If it falls below the band, the setup is dropped.
6. **Fib 2** from the top, with its **0.5 level on L2**. Its **0.618 level is the short price**:
   `short = T − 0.764 × (T − L2)`
7. **SHORT signal:** the first candle after L2 whose high reaches the short price (within 2% of the top-to-L2 range).
   If price goes above the top first, or nothing happens within 60 candles (40 weekly), the setup is dropped.

Fib levels are plain price levels, as TradingView calculates them. Only finished candles are used.
Settings are at the top of `fibo.py`.

On the phone page, **Watching** shows setups on the way:
- **To target**: top and R1 found, price is falling towards the target.
- **In target**: price reached the target area, the low is not confirmed yet.
- **Bouncing**: L2 confirmed, waiting for price to reach the short price.

## Schedule (weekdays)
An all-day runner (`market.yml` + `runner.py`) starts before the market opens and scans about 90 seconds
after each candle closes:
- 15-minute candles: 09:31:30, 09:46:30, ... 15:31:30 IST
- hourly candles: 10:16:30, 11:16:30, ... 15:16:30 and 15:31:30 IST
- daily and weekly candles: 15:31:30 IST
If GitHub starts it late, it catches up at once. Backup start times cover a dropped start.
`scan.yml` is for manual scans (Actions → fibo-scan → Run workflow).

## One-time setup
1. **Settings → Secrets and variables → Actions:** add `TELEGRAM_TOKEN` (and `TELEGRAM_CHAT_ID` once known).
   You can use the same bot and values as the pitchfan repository.
2. **Settings → Pages:** Deploy from a branch, **main**, folder **/ (root)**.
3. Open `https://YOUR-USERNAME.github.io/fibo-scanner/` and add it to your home screen.

This tool finds the pattern only. It is not investment advice; check each chart before trading.
