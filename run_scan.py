"""
Runs the fibo short scan on Nifty 500, writes results for the phone page
(data/*.json, charts/*.png) and sends new SHORT signals to Telegram.

    python run_scan.py --tf auto        # picks timeframes whose candle just closed
    python run_scan.py --tf 15m,1H,D,W  # everything
"""
import argparse
import datetime as dt
import glob
import io
import json
import os
import time

import pandas as pd
import requests

import math

from fibo import SETTINGS, find_setups, plot_setup, fib1_levels, fib2_levels

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DATA, CHARTS = "data", "charts"
PERIOD = {"15m": ("60d", "15m"), "1H": ("365d", "60m"), "D": ("5y", "1d"), "W": ("15y", "1wk")}
RECENT = {"15m": 4, "1H": 3, "D": 3, "W": 2}   # a signal counts as "new" for this many candles
TF_NAME = {"15m": "15 min", "1H": "Hourly", "D": "Daily", "W": "Weekly"}
TF_ORDER = ["15m", "1H", "D", "W"]
MAX_WATCH_CHARTS = 40
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


# ---------------------------------------------------------------- symbols
def symbols():
    urls = ["https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
            "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"]
    for u in urls:
        try:
            r = requests.get(u, headers=UA, timeout=20)
            r.raise_for_status()
            syms = pd.read_csv(io.StringIO(r.text))["Symbol"].dropna().str.strip().tolist()
            if len(syms) > 400:
                with open("symbols.txt", "w") as f:
                    f.write("\n".join(syms))
                print(f"Nifty 500 list: {len(syms)} symbols from {u}")
                return syms
        except Exception as e:
            print("symbol list failed:", u, e)
    if not os.path.exists("symbols.txt"):
        raise SystemExit("Could not download the Nifty 500 list. Upload a symbols.txt file "
                         "(one NSE symbol per line, e.g. MCX) to the repository and run again.")
    with open("symbols.txt") as f:   # last saved copy
        syms = [s.strip() for s in f if s.strip() and not s.startswith("#")]
    print(f"Using saved symbols.txt ({len(syms)} symbols)")
    return syms


# ---------------------------------------------------------------- prices
def download(syms, tf):
    import yfinance as yf
    period, interval = PERIOD[tf]
    out = {}
    for i in range(0, len(syms), 100):
        batch = syms[i:i + 100]
        ticks = [s + ".NS" for s in batch]
        for attempt in range(3):
            try:
                df = yf.download(ticks, period=period, interval=interval, group_by="ticker",
                                 auto_adjust=False, threads=True, progress=False)
                break
            except Exception as e:
                print("download retry", attempt, e)
                time.sleep(5)
        else:
            continue
        for s, t in zip(batch, ticks):
            try:
                d = df[t] if len(ticks) > 1 else df
                d = d[["Open", "High", "Low", "Close"]].dropna()
                if len(d) > 40:
                    out[s] = drop_unfinished(d, tf)
            except Exception:
                pass
    last = max((v.index[-1] for v in out.values()), default=None)
    print(f"{tf}: prices for {len(out)}/{len(syms)} symbols, last finished candle {last}")
    return out


def drop_unfinished(d, tf):
    """Signals must use finished candles only (close above L50)."""
    idx = d.index
    if idx.tz is None:
        idx = idx.tz_localize(IST)
    else:
        idx = idx.tz_convert(IST)
    d = d.copy()
    d.index = idx
    last = idx[-1]
    now = dt.datetime.now(IST)
    if tf == "15m":
        end = min(last + pd.Timedelta(minutes=15), last.normalize() + pd.Timedelta(hours=15, minutes=30))
    elif tf == "1H":
        end = min(last + pd.Timedelta(minutes=60), last.normalize() + pd.Timedelta(hours=15, minutes=30))
    elif tf == "D":
        end = last.normalize() + pd.Timedelta(hours=15, minutes=30)
    else:  # weekly candle starts Monday, ends Friday 15:30
        end = last.normalize() + pd.Timedelta(days=4, hours=15, minutes=30)
    if now < end + pd.Timedelta(minutes=1):
        d = d.iloc[:-1]
    return d


# ---------------------------------------------------------------- telegram
def telegram(text, photo=None):
    """Send a message. Returns True if Telegram accepted it, False if it failed,
    None if Telegram is not configured (no token)."""
    tok = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok:
        print("Telegram: TELEGRAM_TOKEN secret is empty or missing - not sending")
        return None
    base = f"https://api.telegram.org/bot{tok}"
    if not chat:
        try:
            ups = requests.get(base + "/getUpdates", timeout=20).json().get("result", [])
            chats = [u.get("message", u.get("my_chat_member", {})).get("chat", {}).get("id") for u in ups]
            chats = [c for c in chats if c]
            chat = str(chats[-1]) if chats else ""
            print("Telegram chat id found:", chat or "none - send /start to your bot first")
        except Exception as e:
            print("Telegram getUpdates failed:", e)
        if not chat:
            return False
    try:
        if photo and os.path.exists(photo):
            with open(photo, "rb") as f:
                r = requests.post(base + "/sendPhoto", data={"chat_id": chat, "caption": text, "parse_mode": "HTML"},
                                  files={"photo": f}, timeout=30)
        else:
            r = requests.post(base + "/sendMessage", data={"chat_id": chat, "text": text, "parse_mode": "HTML"},
                              timeout=30)
        try:
            j = r.json()
        except Exception:
            j = {}
        if r.status_code == 200 and j.get("ok"):
            return True
        tg_note(f"alert send FAILED (HTTP {r.status_code}): {j.get('description') or r.text[:200]}")
        if r.status_code == 401 or r.status_code == 404:
            print("  -> TELEGRAM_TOKEN looks wrong. Copy the token from @BotFather again.")
        elif "chat not found" in str(j.get("description", "")).lower():
            print("  -> TELEGRAM_CHAT_ID is wrong, or you have not pressed Start in your bot yet.")
        elif "blocked" in str(j.get("description", "")).lower():
            print("  -> You have blocked the bot. Unblock it and press Start.")
        return False
    except Exception as e:
        print("Telegram send failed:", e)
        return False


TG_LOG = []
SEEN = []   # signals already added to history (separate from Telegram 'sent')


def tg_note(msg):
    print(msg)
    TG_LOG.append(msg)


def telegram_check():
    import re
    tok = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    tg_note(f"token: {'set' if tok else 'MISSING'}"
            + (f", length {len(tok)}, format {'OK' if re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{30,}', tok) else 'NOT like 123456:ABC...'}" if tok else ""))
    tg_note(f"chat id: {'set' if chat else 'MISSING'}"
            + (f", {'numeric OK' if re.fullmatch(r'-?[0-9]+', chat) else 'NOT a number'}, {len(chat.lstrip('-'))} digits" if chat else ""))
    if not tok:
        return
    base = f"https://api.telegram.org/bot{tok}"
    try:
        j = requests.get(base + "/getMe", timeout=20).json()
        tg_note("getMe: OK, bot @" + j["result"].get("username", "?") if j.get("ok") else f"getMe: token rejected -> {j.get('description')}")
        if not j.get("ok"):
            return
        ups = requests.get(base + "/getUpdates", timeout=20).json().get("result", [])
        ids = sorted({str(u.get("message", u.get("my_chat_member", {})).get("chat", {}).get("id")) for u in ups} - {"None"})
        tg_note(f"getUpdates: {len(ups)} recent updates; people who messaged the bot: {len(ids)}"
                + (f"; chat id matches one of them: {chat in ids}" if chat else ""))
        if not chat and ids:
            tg_note(f"chat id found: {ids[-1]}  -> add it as the TELEGRAM_CHAT_ID secret")
        target = chat or (ids[-1] if ids else "")
        if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and target:
            # manual runs only: confirm Telegram works (scheduled runs stay quiet)
            j = requests.post(base + "/sendMessage", data={"chat_id": target, "text":
                "Fibo scanner: manual run started, Telegram is connected. New signals are sent once; "
                "signals already sent are not repeated."}, timeout=20).json()
            tg_note("test message: SENT" if j.get("ok") else f"test message: FAILED -> {j.get('description')}")
    except Exception as e:
        tg_note(f"check failed: {e}")


def save_tg_log():
    try:
        with open(f"{DATA}/telegram_status.txt", "w") as f:
            f.write(dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST") + "\n" + "\n".join(TG_LOG) + "\n")
    except Exception as e:
        print("could not write telegram_status:", e)


# ---------------------------------------------------------------- helpers
def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=str)


def money(x):
    return f"{x:,.2f}"


# ---------------------------------------------------------------- main
def row_of(s, df, sym, tf):
    idx = df.index
    t = lambda i: str(idx[i])[:16] if i >= 0 else ""
    f1 = fib1_levels(s.t, s.r1)
    row = {"symbol": sym, "tf": tf, "status": s.status, "reason": s.reason,
           "top": [t(s.t_i), round(float(s.t), 2)], "r1": [t(s.r1_i), round(float(s.r1), 2)],
           "target": round(float(s.target), 2), "fib1_50": round(f1[0.5], 2),
           "last_close": round(float(df["Close"].iloc[-1]), 2)}
    if not math.isnan(s.l2):
        row.update(l2=[t(s.l2_i), round(float(s.l2), 2)], short=round(float(s.short), 2))
        row["to_short_pct"] = round((s.short - row["last_close"]) / row["last_close"] * 100, 2)
    if s.sig_i >= 0:
        row.update(signal_date=t(s.sig_i), bars_ago=len(df) - 1 - s.sig_i,
                   top_above_pct=round((s.t - s.short) / s.short * 100, 2))
    else:
        row["to_target_pct"] = round((s.target - row["last_close"]) / row["last_close"] * 100, 2)
    return row


def scan_tf(tf, syms, sent, history, prices=None):
    cfg = SETTINGS[tf]
    prices = prices if prices is not None else download(syms, tf)
    for f in glob.glob(f"{CHARTS}/{tf}_*.png"):
        os.remove(f)
    signals, watching, charts_left = [], [], MAX_WATCH_CHARTS
    for sym, df in prices.items():
        try:
            setups = find_setups(df, sym, tf, cfg)
        except Exception as e:
            print(sym, tf, "error", e)
            continue
        for s in setups:
            row = row_of(s, df, sym, tf)
            if s.status == "SHORT":
                if not (0 <= row["bars_ago"] < RECENT[tf]):
                    continue
                chart = f"{CHARTS}/{tf}_{sym}_{row['top'][0][:10]}.png"
                plot_setup(df, s, chart)
                row["chart"] = chart
                signals.append(row)
                key = f"{sym}|{tf}|{row['top'][0]}|{row['l2'][0]}"
                if key not in sent:
                    ok = telegram(f"<b>FIBO SHORT</b>\n<b>{sym}</b> · {TF_NAME[tf]}\n"
                                  f"Short price {money(s.short)} (fib 2 0.618) · candle {row['signal_date']}\n"
                                  f"Top {money(s.t)} · L2 {money(s.l2)} · target was {money(s.target)}", chart)
                    if ok is True:   # only count it as sent when Telegram accepted it
                        sent.append(key)
                if key not in SEEN:
                    SEEN.append(key)
                    history.insert(0, {**row, "found": dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M")})
            else:
                row["_s"] = s
                watching.append(row)
    # bouncing first (closest to the short price), then in target, then falling (closest to target)
    rank = {"BOUNCING": 0, "IN TARGET": 1, "FALLING": 2}
    watching.sort(key=lambda r: (rank.get(r["status"], 3), abs(r.get("to_short_pct", r.get("to_target_pct", 0)))))
    for r in watching:
        s = r.pop("_s")
        if charts_left > 0 and r["status"] != "FALLING":
            chart = f"{CHARTS}/{tf}_{r['symbol']}_{r['top'][0][:10]}_w.png"
            plot_setup(prices[r["symbol"]], s, chart)
            r["chart"] = chart
            charts_left -= 1
    signals.sort(key=lambda r: r["bars_ago"])
    save_json(f"{DATA}/tf_{tf}.json", {
        "tf": tf, "updated": dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
        "scanned": len(prices), "signals": signals, "watching": watching})
    print(f"{tf}: {len(signals)} short signals, {len(watching)} watching")


def auto_tfs(now=None):
    """Timeframes whose candle closed in the last 15 minutes (market 09:15-15:30 IST)."""
    now = now or dt.datetime.now(IST)
    mins = now.hour * 60 + now.minute
    open_, close = 9 * 60 + 15, 15 * 60 + 30
    tfs = ["15m", "1H"]                     # cheap enough to scan on every run
    if mins >= close + 10 or mins < open_:  # after the close: daily and weekly too
        tfs += ["D", "W"]
    return tfs or ["15m"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="auto")
    args = ap.parse_args()
    telegram_check()
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(CHARTS, exist_ok=True)
    syms = symbols()
    sent = load_json(f"{DATA}/sent.json", [])
    history = load_json(f"{DATA}/history.json", [])
    SEEN.extend(load_json(f"{DATA}/seen.json", None) or list(sent))   # first time: everything already in history
    want = auto_tfs() if args.tf.strip().lower() == "auto" else args.tf.split(",")
    norm = {t.lower(): t for t in TF_ORDER}
    for tf in [norm[t.strip().lower()] for t in want if t.strip().lower() in norm]:
        scan_tf(tf, syms, sent, history)
    save_json(f"{DATA}/sent.json", sent[-3000:])
    save_json(f"{DATA}/seen.json", SEEN[-3000:])
    save_json(f"{DATA}/history.json", history[:300])
    save_tg_log()


if __name__ == "__main__":
    main()
