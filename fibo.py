"""
Fibo short setup (rules from the TCS weekly study).

  T   Top: a candle high with no higher high in the 50 candles before it.
  R1  First retracement low: the lowest low in the 15 candles after T; the next 3 candles must not go below it.
  Fib 1 from T, with its 0.618 level on R1  ->  its 0 level is the TARGET:
          target = T - (T - R1) / 0.382
  Price must fall into the target band (the end point of fib 1's dotted line, +- target_pct % of that
  price: weekly 2, daily 1.5, hourly 1, 15 min 0.5) without going above T. Below the band = dropped.
  L2  The low made in the target area (lowest low after the target is reached), confirmed by
      2 candles without a lower low. If price makes a lower low later, L2 moves down.
  Fib 2 from T, with its 0.5 level on L2  ->  its 0.618 level is the SHORT price:
          short = T - 0.764 * (T - L2)
  SHORT signal: the first candle after L2 whose high reaches the short price.

Fib levels are plain price levels (as TradingView calculates them).
"""
import math
from dataclasses import dataclass

import numpy as np

# ---------------------------------------------------------------- settings
#   top_lookback : no higher high in this many candles before the top (your rule: 50)
#   r1_max       : R1 = lowest low in this many candles after the top (your rule: 15)
#   r1_bounce    : candles after R1 that must not go below it (your rule: 3)
#   l2_confirm   : candles after L2 without a lower low before L2 counts
#   max_wait     : candles after L2 to wait for the short price
#   target_pct   : target band = fib 1 end point (level 0) +- this % of that price (your rule)
SETTINGS = {
    "15m": dict(top_lookback=50, r1_max=15, r1_bounce=3, l2_confirm=2, max_wait=60, target_pct=0.5),
    "1H":  dict(top_lookback=50, r1_max=15, r1_bounce=3, l2_confirm=2, max_wait=60, target_pct=1.0),
    "D":   dict(top_lookback=50, r1_max=15, r1_bounce=3, l2_confirm=2, max_wait=60, target_pct=1.5),
    "W":   dict(top_lookback=50, r1_max=15, r1_bounce=3, l2_confirm=2, max_wait=40, target_pct=2.0),
}
TOUCH_ZONE = 0.02    # high within 2% of the top-to-L2 range below the short price counts as reaching it


@dataclass
class FiboSetup:
    symbol: str
    tf: str
    status: str          # SHORT / BOUNCING (L2 found, waiting for short price) / FALLING (heading to target)
    reason: str
    t_i: int
    t: float
    r1_i: int
    r1: float
    target: float
    g_i: int = -1         # first candle in the target area
    l2_i: int = -1
    l2: float = float("nan")
    short: float = float("nan")
    sig_i: int = -1


def fib1_levels(t, r1):
    p0 = t - (t - r1) / 0.382
    return {lv: p0 + lv * (t - p0) for lv in (0.0, 0.5, 0.618, 1.0)}


def fib2_levels(t, l2):
    p0 = t - (t - l2) / 0.5
    return {lv: p0 + lv * (t - p0) for lv in (0.0, 0.5, 0.618, 1.0)}


def short_price(t, l2):
    return t - 0.764 * (t - l2)


def is_top(H, i, look):
    return i >= look and H[i] > H[i - look:i].max()


def find_setups(df, symbol, tf, cfg):
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    H, L = df["High"].values, df["Low"].values
    n = len(df)
    out = []
    if n < cfg["top_lookback"] + 10:
        return out
    for ti in range(cfg["top_lookback"], n - 3):
        if not is_top(H, ti, cfg["top_lookback"]):
            continue
        T = H[ti]
        # R1: lowest low in the r1_max candles after the top; the next r1_bounce candles must not go below it
        end = min(n, ti + cfg["r1_max"] + 1)
        if H[ti + 1:end].max() > T:              # top broken inside the window
            continue
        r1i = ti + 1 + int(np.argmin(L[ti + 1:end]))
        nb = cfg["r1_bounce"]
        if r1i + nb >= n or L[r1i + 1:r1i + nb + 1].min() < L[r1i] or H[ti + 1:r1i + nb + 1].max() > T:
            continue
        R1 = L[r1i]
        target = fib1_levels(T, R1)[0.0]
        band = target * cfg["target_pct"] / 100.0
        zone_top, zone_bottom = target + band, target - band
        s = FiboSetup(symbol, tf, "FALLING", "heading to the target", ti, T, r1i, R1, target)
        j = r1i + 1
        # fall to the target area without going above the top
        while j < n:
            if H[j] > T:
                s = None
                break
            if L[j] <= zone_top:
                s.g_i = j
                break
            j += 1
        if s is None:
            continue
        if s.g_i < 0:
            out.append(s)          # still falling towards the target
            continue
        # L2 and the bounce to the short price
        l2i = s.g_i
        j = s.g_i + 1
        done = False
        while j < n:
            if L[j] < L[l2i]:
                l2i = j
                if L[l2i] < zone_bottom:
                    s, done = None, True
                    break
                j += 1
                continue
            confirmed = j - l2i >= cfg["l2_confirm"] and L[l2i + 1:l2i + cfg["l2_confirm"] + 1].min() >= L[l2i]
            if confirmed:
                sp = short_price(T, L[l2i])
                if H[j] >= sp - TOUCH_ZONE * (T - L[l2i]):
                    s.status, s.reason = "SHORT", "bounced from the target area to fib 2 0.618"
                    s.l2_i, s.l2, s.short, s.sig_i = l2i, L[l2i], sp, j
                    done = True
                    break
                if j - l2i > cfg["max_wait"]:
                    s, done = None, True
                    break
            if H[j] > T:
                s, done = None, True
                break
            j += 1
        if s is None:
            continue
        if not done:
            s.l2_i, s.l2 = l2i, L[l2i]
            s.short = short_price(T, L[l2i])
            ok = n - 1 - l2i >= cfg["l2_confirm"] and L[l2i + 1:].min() >= L[l2i]
            s.status = "BOUNCING" if ok else "IN TARGET"
            s.reason = ("bouncing from the target area, waiting for fib 2 0.618" if ok
                        else "in the target area, low not confirmed yet")
        out.append(s)
    return out


# ---------------------------------------------------------------- plot
def plot_setup(df, s, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import ScalarFormatter
    end_i = s.sig_i if s.sig_i >= 0 else len(df) - 1
    lo = max(0, s.t_i - 40)
    hi = min(len(df), end_i + 15)
    d = df.iloc[lo:hi]
    x = np.arange(lo, hi)
    fig, ax = plt.subplots(figsize=(9, 5))
    for xi, (o, h, l, c) in zip(x, d[["Open", "High", "Low", "Close"]].values):
        col = "#26a69a" if c >= o else "#ef5350"
        ax.vlines(xi, l, h, color=col, lw=1)
        ax.vlines(xi, min(o, c), max(o, c), color=col, lw=3)
    f1 = fib1_levels(s.t, s.r1)
    ax.hlines(f1[0.618], s.t_i, hi, color="#d6336c", lw=1, ls=":", label=f"fib 1 0.618 = R1 {f1[0.618]:.2f}")
    ax.hlines(s.target, s.t_i, hi, color="#7f8c8d", lw=1.5, ls="--", label=f"target (fib 1 level 0) {s.target:.2f}")
    if not math.isnan(s.l2):
        f2 = fib2_levels(s.t, s.l2)
        x0 = s.l2_i if s.l2_i >= 0 else s.t_i
        ax.fill_between([s.t_i, hi], f2[0.5], f2[0.618], color="#d6336c", alpha=0.15)
        ax.hlines(f2[0.618], s.t_i, hi, color="#d6336c", lw=2, label=f"fib 2 0.618 = SHORT {f2[0.618]:.2f}")
        ax.hlines(f2[0.5], s.t_i, hi, color="#5a9e3a", lw=2, label=f"fib 2 0.5 = L2 {f2[0.5]:.2f}")
        ax.annotate("L2", (s.l2_i, s.l2), xytext=(0, -14), textcoords="offset points", fontsize=11, fontweight="bold", color="red", ha="center")
    ax.annotate("Top", (s.t_i, s.t), xytext=(0, 6), textcoords="offset points", fontsize=11, fontweight="bold", color="red", ha="center")
    ax.annotate("R1", (s.r1_i, s.r1), xytext=(0, -14), textcoords="offset points", fontsize=11, fontweight="bold", color="red", ha="center")
    if s.sig_i >= 0:
        ax.annotate("SHORT", (s.sig_i, s.short), xytext=(0, 40), textcoords="offset points", arrowprops=dict(arrowstyle="->"),
                    fontsize=11, fontweight="bold", ha="center")
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(ScalarFormatter())
    ax.yaxis.set_minor_formatter(ScalarFormatter())
    ymin = min(d["Low"].min(), s.target) * 0.96
    ax.set_ylim(ymin, d["High"].max() * 1.05)
    ax.set_title(f"{s.symbol} {s.tf}  {s.status}: {s.reason}", fontsize=10)
    step = max(1, len(x) // 10)
    ax.set_xticks(x[::step])
    ax.set_xticklabels([str(t)[:10] for t in d.index[::step]], rotation=30, fontsize=8)
    ax.legend(loc="lower left", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)
