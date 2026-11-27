#!/usr/bin/env python3
"""Render one 1920x1080 live BTC chart frame for the Muse Academy live stream.

Data: Kraken public OHLC (15m + 1m candles, no key) — the SINGLE source of
truth for price, 24h change, candles, MA20 and RSI. Price = close of the
last 15m candle; 24h change = (last close / first 24h open - 1) * 100.
CoinGecko spot is only a cross-check (warning if it differs by >1%).
DEGRADED MODE: if the Kraken OHLC feed fails, the render does NOT abort —
it draws a "DATA PAUSED" frame with the CoinGecko spot price and 24h
change, no candles, no RSI/MA20, so viewers see the outage instead of a
frozen frame. If CoinGecko is down too, the render aborts and
stream_loop keeps the last good frame.
Output: PNG 1920x1080, brand palette navy #0A1628 / cyan #22D3EE / orange #F59E0B.
Indicators (educational, NOT trading advice): MA20 on candles, RSI(14) panel.
Plus a 1-minute candle strip for the last hour, so the price visibly moves;
re-render every 10s.
Plus a data row (UTC clock, block height, fee, 24h volume, Fear & Greed).
Usage: python3 render_chart.py [out.png]  (default: live-frame.png next to script)
"""
import json
import os
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone, timedelta

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
NAVY = (10, 22, 40)
NAVY2 = (16, 34, 62)
CYAN = (34, 211, 238)
ORANGE = (245, 158, 11)
WHITE = (255, 255, 255)
GREY = (148, 163, 184)
GREEN = (34, 197, 94)
RED = (239, 68, 68)
GRID = (30, 58, 95)

FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "MuseAcademy-live-chart/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch():
    # Kraken OHLC 15m, last ~96 candles = 24h. If this feed fails, we fall
    # into degraded mode (price from CoinGecko spot, no candles) instead of
    # aborting — the frame then tells viewers the chart data is paused.
    degraded = False
    candles, candles1 = [], None
    price, chg24 = None, 0.0
    extra = {}
    try:
        ohlc = get("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=15")
        if ohlc.get("error"):
            raise RuntimeError(f"Kraken error: {ohlc['error']}")
        candles = [c for c in list(ohlc["result"].values())[0]
                   if isinstance(c, list) and len(c) >= 6][-96:]
        if not candles:
            raise RuntimeError("Kraken returned no candles")
    except Exception as e:
        degraded = True
        print(f"Kraken OHLC failed ({e}) — degraded mode: price from CoinGecko spot",
              file=sys.stderr)
    if degraded:
        # No candles at all: price + 24h change + 24h volume from CoinGecko.
        # If CoinGecko is down too, this raises and the render aborts
        # (stream_loop keeps the last good frame).
        cg = get("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin"
                 "&vs_currencies=usd&include_24hr_change=true&include_24hr_vol=true")
        price = float(cg["bitcoin"]["usd"])
        chg24 = float(cg["bitcoin"].get("usd_24h_change") or 0.0)
        extra["cg_price"] = price
        extra["cg_diff_pct"] = None
        if cg["bitcoin"].get("usd_24h_vol"):
            extra["vol24_usd"] = float(cg["bitcoin"]["usd_24h_vol"])
    else:
        # Kraken OHLC 1m, last 60 candles = last hour (moving strip)
        try:
            ohlc1 = get("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1")
            if not ohlc1.get("error"):
                candles1 = [c for c in list(ohlc1["result"].values())[0]
                            if isinstance(c, list) and len(c) >= 6][-60:]
        except Exception:
            candles1 = None
        # Price + 24h change, BOTH from Kraken candles (single source of truth).
        # Price = close of the last 15m candle; 24h change vs open of the first
        # of the last 96 candles (~24h ago). Never mix in another source.
        price = float(candles[-1][4])
        open24 = float(candles[0][1])
        chg24 = (price / open24 - 1.0) * 100.0 if open24 else 0.0
        # CoinGecko: cross-check only. If it differs by >1% we still display
        # Kraken (a warning is printed); if the check itself fails, ignore it.
        extra_cg = {}
        try:
            cg = get("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true")
            cg_price = float(cg["bitcoin"]["usd"])
            cg_diff = (cg_price - price) / price * 100.0
            extra_cg = {"cg_price": cg_price, "cg_diff_pct": cg_diff}
            if abs(cg_diff) > 1.0:
                print(f"WARNING: CoinGecko spot ${cg_price:,.2f} differs from Kraken last close "
                      f"${price:,.2f} by {cg_diff:+.2f}% — display keeps Kraken", file=sys.stderr)
        except Exception as e:
            print(f"CoinGecko cross-check failed ({e}); using Kraken only", file=sys.stderr)
        extra.update(extra_cg)
    # Extra dashboard data (all optional; a failure just hides that field)
    try:
        fng = get("https://api.alternative.me/fng/?limit=1")
        d0 = fng["data"][0]
        extra["fng"] = (int(d0["value"]), str(d0["value_classification"]))
    except Exception:
        pass
    try:
        extra["block"] = int(get("https://mempool.space/api/blocks/tip/height"))
    except Exception:
        pass
    try:
        fees = get("https://mempool.space/api/v1/fees/recommended")
        extra["fee"] = int(fees.get("halfHourFee", 0))
    except Exception:
        pass
    try:
        tk = get("https://api.kraken.com/0/public/Ticker?pair=XBTUSD")
        vol24 = float(list(tk["result"].values())[0]["v"][1])
        extra["vol24_usd"] = vol24 * price
    except Exception:
        pass
    return candles, candles1, price, chg24, extra, degraded


def rsi(closes, period=14):
    if len(closes) <= period:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100.0 - 100.0 / (1.0 + rs)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "live-frame.png"
    candles, candles1, price, chg24, extra, degraded = fetch()
    closes = [float(c[4]) for c in candles]
    highs = [float(c[2]) for c in candles]
    lows = [float(c[3]) for c in candles]
    opens = [float(c[1]) for c in candles]
    if degraded:
        # No candles: chart area shows a DATA PAUSED banner instead.
        lo, hi = 0.0, 1.0
    else:
        lo, hi = min(lows), max(highs)
        pad = (hi - lo) * 0.06 or 1.0
        lo, hi = lo - pad, hi + pad

    ma20 = None
    if len(closes) >= 20:
        ma20 = [sum(closes[i - 19:i + 1]) / 20 for i in range(19, len(closes))]
    r = rsi(closes)

    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    f_tag = ImageFont.truetype(FONT_B, 34)
    f_price = ImageFont.truetype(FONT_B, 84)
    f_mid = ImageFont.truetype(FONT_B, 40)
    f_small = ImageFont.truetype(FONT_R, 30)
    f_small_b = ImageFont.truetype(FONT_B, 30)

    # --- top bar ---
    d.rectangle([0, 0, W, 130], fill=NAVY2)
    d.text((48, 44), "MUSE ACADEMY", font=f_tag, fill=CYAN)
    # LIVE badge placed after the measured brand text, never overlapping it
    tag_w = d.textlength("MUSE ACADEMY", font=f_tag)
    bx0 = int(48 + tag_w + 24)
    bx1 = bx0 + 140
    d.rounded_rectangle([bx0, 42, bx1, 92], radius=10, fill=RED)
    d.text((bx0 + 22, 50), "● LIVE", font=f_small_b, fill=WHITE)
    if degraded:
        d.text((bx1 + 30, 44), "BITCOIN  •  BTC / USD  •  DATA PAUSED", font=f_tag, fill=ORANGE)
    else:
        d.text((bx1 + 30, 44), "BITCOIN  •  BTC / USD  •  15 MIN", font=f_tag, fill=GREY)
    price_txt = f"${price:,.2f}"
    chg_txt = f"{chg24:+.2f}%  24h"
    chg_col = GREEN if chg24 >= 0 else RED
    pw = d.textlength(price_txt, font=f_price)
    d.text((W - 48 - pw, 22), price_txt, font=f_price, fill=WHITE)
    cw = d.textlength(chg_txt, font=f_mid)
    d.text((W - 48 - cw, 118 - 14), chg_txt, font=f_mid, fill=chg_col)

    # --- chart area (24h, 15m candles) ---
    x0, x1, y0, y1 = 90, 1780, 170, 680
    d.rectangle([x0 - 20, y0 - 20, x1 + 130, y1 + 20], outline=GRID, width=2)
    if degraded:
        # No candles: tell viewers plainly instead of drawing stale data.
        f_big = ImageFont.truetype(FONT_B, 64)
        f_msg = ImageFont.truetype(FONT_R, 34)
        cx_mid = (x0 + x1) / 2
        t1 = "CHART DATA PAUSED"
        d.text((cx_mid - d.textlength(t1, font=f_big) / 2, 300), t1, font=f_big, fill=ORANGE)
        t2 = "Kraken chart feed is temporarily unavailable."
        d.text((cx_mid - d.textlength(t2, font=f_msg) / 2, 400), t2, font=f_msg, fill=WHITE)
        t3 = "Price shown from CoinGecko. Reconnecting..."
        d.text((cx_mid - d.textlength(t3, font=f_msg) / 2, 450), t3, font=f_msg, fill=GREY)
    else:
        # horizontal grid + price labels
        for i in range(5):
            gy = y0 + (y1 - y0) * i / 4
            pv = hi - (hi - lo) * i / 4
            d.line([(x0, gy), (x1, gy)], fill=GRID, width=1)
            d.text((x1 + 16, gy - 16), f"${pv:,.0f}", font=f_small, fill=GREY)
        n = len(candles)
        bw = (x1 - x0) / n
        cw_ = max(3, int(bw * 0.62))
        for i, c in enumerate(candles):
            cx = x0 + bw * i + bw / 2
            o, h_, l_, cl = float(c[1]), float(c[2]), float(c[3]), float(c[4])
            col = GREEN if cl >= o else RED
            yh = y0 + (hi - h_) / (hi - lo) * (y1 - y0)
            yl = y0 + (hi - l_) / (hi - lo) * (y1 - y0)
            yo = y0 + (hi - o) / (hi - lo) * (y1 - y0)
            yc = y0 + (hi - cl) / (hi - lo) * (y1 - y0)
            d.line([(cx, yh), (cx, yl)], fill=col, width=2)
            d.rectangle([cx - cw_ / 2, min(yo, yc), cx + cw_ / 2, max(yo, yc)], fill=col)
        # MA20 line
        if ma20:
            pts = []
            for j, v in enumerate(ma20):
                i = j + 19
                cx = x0 + bw * i + bw / 2
                cy = y0 + (hi - v) / (hi - lo) * (y1 - y0)
                pts.append((cx, cy))
            d.line(pts, fill=CYAN, width=3)
            d.rectangle([x0 + 4, y0 + 4, x0 + 92, y0 + 40], fill=NAVY)
            d.text((x0 + 8, y0 + 8), "MA20", font=f_small_b, fill=CYAN)

    # --- moving strip: last 60 min, 1m candles (refreshes every 10s) ---
    if candles1:
        mx0, mx1, my0, my1 = 90, 1780, 745, 850
        d.rectangle([mx0 - 20, my0 - 20, mx1 + 130, my1 + 10], outline=GRID, width=2)
        mhi = max(float(c[2]) for c in candles1)
        mlo = min(float(c[3]) for c in candles1)
        mpad = (mhi - mlo) * 0.08 or 1.0
        mhi, mlo = mhi + mpad, mlo - mpad
        mn = len(candles1)
        mbw = (mx1 - mx0) / mn
        mcw = max(2, int(mbw * 0.62))
        for i, c in enumerate(candles1):
            cx = mx0 + mbw * i + mbw / 2
            o, h_, l_, cl = float(c[1]), float(c[2]), float(c[3]), float(c[4])
            col = GREEN if cl >= o else RED
            yh = my0 + (mhi - h_) / (mhi - mlo) * (my1 - my0)
            yl = my0 + (mhi - l_) / (mhi - mlo) * (my1 - my0)
            yo = my0 + (mhi - o) / (mhi - mlo) * (my1 - my0)
            yc = my0 + (mhi - cl) / (mhi - mlo) * (my1 - my0)
            d.line([(cx, yh), (cx, yl)], fill=col, width=2)
            d.rectangle([cx - mcw / 2, min(yo, yc), cx + mcw / 2, max(yo, yc)], fill=col)
        # Kraken last-close line across the strip (same price as the top bar)
        py = my0 + (mhi - price) / (mhi - mlo) * (my1 - my0)
        if my0 <= py <= my1:
            d.line([(mx0, py), (mx1, py)], fill=CYAN, width=2)
        lbl = "LAST 60 MIN  •  1 MIN"
        lw = d.textlength(lbl, font=f_small_b)
        d.rectangle([mx0 + 4, my0 + 4, mx0 + 16 + lw, my0 + 40], fill=NAVY)
        d.text((mx0 + 8, my0 + 8), lbl, font=f_small_b, fill=CYAN)
    elif degraded:
        mx0, mx1, my0, my1 = 90, 1780, 745, 850
        d.rectangle([mx0 - 20, my0 - 20, mx1 + 130, my1 + 10], outline=GRID, width=2)
        t = "1-MIN DATA PAUSED"
        d.text(((mx0 + mx1) / 2 - d.textlength(t, font=f_small_b) / 2, (my0 + my1) / 2 - 15),
               t, font=f_small_b, fill=GREY)

    # --- bottom strip: indicators + data row + disclaimer ---
    wib = datetime.now(timezone(timedelta(hours=7)))
    utc = datetime.now(timezone.utc)
    d.text((48, 870), "EDUCATIONAL INDICATORS", font=f_tag, fill=CYAN)
    if degraded:
        d.text((48, 915), "Indicators paused — chart data unavailable", font=f_mid, fill=GREY)
    else:
        rsi_txt = f"RSI(14): {r:.1f}" if r is not None else "RSI(14): -"
        rsi_note = ""
        if r is not None:
            rsi_note = " (overbought)" if r >= 70 else (" (oversold)" if r <= 30 else " (neutral)")
        ma_note = ""
        if ma20:
            ma_note = "Price above MA20" if price >= ma20[-1] else "Price below MA20"
        d.text((48, 915), f"{rsi_txt}{rsi_note}    •    {ma_note}", font=f_mid, fill=WHITE)
    # data row: UTC clock, block height, fee, 24h volume, Fear & Greed
    f_data = ImageFont.truetype(FONT_R, 26)
    f_data_b = ImageFont.truetype(FONT_B, 26)
    segs = [(f"UTC {utc.strftime('%H:%M:%S')}", GREY)]
    if extra.get("block"):
        segs.append((f"  •  BLOCK {extra['block']:,}", GREY))
    if extra.get("fee"):
        segs.append((f"  •  FEE {extra['fee']} sat/vB", GREY))
    if extra.get("vol24_usd"):
        v = extra["vol24_usd"]
        vtxt = f"${v/1e9:.2f}B" if v >= 1e9 else f"${v/1e6:.0f}M"
        segs.append((f"  •  24H VOL {vtxt}", GREY))
    if extra.get("fng"):
        fval, fcls = extra["fng"]
        fcol = RED if fval <= 24 else (ORANGE if fval <= 44 else (GREY if fval <= 55 else GREEN))
        segs.append((f"  •  FEAR & GREED {fval} ({fcls.upper()})", fcol))
    x = 48
    for txt, col in segs:
        ft = f_data_b if "FEAR" in txt else f_data
        d.text((x, 963), txt, font=ft, fill=col)
        x += d.textlength(txt, font=ft)
    footer = ("Not financial advice. Data: CoinGecko spot (degraded) — Kraken chart feed "
              "paused, reconnecting." if degraded else
              "Not financial advice. Data: Kraken OHLC 15 min + 1 min.")
    d.text((48, 1005), footer, font=f_small, fill=GREY)
    d.text((W - 48 - d.textlength(wib.strftime("Updated %H:%M:%S WIB"), font=f_small),
            1005), wib.strftime("Updated %H:%M:%S WIB"), font=f_small, fill=GREY)

    # Write to a temp file in the same directory, then atomic-rename.
    _dir = os.path.dirname(os.path.abspath(out)) or "."
    _fd, tmp_path = tempfile.mkstemp(prefix=".frame-", suffix=".png", dir=_dir)
    os.close(_fd)
    img.save(tmp_path)
    # Atomic publish: ffmpeg reads this file once per second while the
    # background loop re-renders it. Writing directly to `out` leaves a
    # partially-written PNG that ffmpeg rejects ("Invalid PNG signature"),
    # which froze run #8's video and killed the stream after ~9 min.
    # A temp file + os.replace() is atomic, so ffmpeg always sees a
    # complete frame (old or new), never a partial one.
    os.replace(tmp_path, out)
    cg_note = ""
    if extra.get("cg_diff_pct") is not None:
        cg_note = f" cg_spot=${extra['cg_price']:,.2f} cg_diff={extra['cg_diff_pct']:+.2f}%"
    src = "coingecko spot (DEGRADED)" if degraded else "kraken last 15m close"
    open_txt = f" open24=${opens[0]:,.2f}" if opens else ""
    print(f"wrote {out} {img.size} price=${price:,.2f} ({src})"
          f"{open_txt} chg24={chg24:+.2f}% rsi={r}{cg_note}")


if __name__ == "__main__":
    main()
