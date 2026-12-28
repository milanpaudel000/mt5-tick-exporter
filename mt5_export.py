"""Export real ticks from a running MetaTrader 5 terminal and build 1-minute candles.

Example: python mt5_export.py --symbol XAUUSD 2026-01 2026-02
Read only: never logs in and never sends orders.
Times are your broker's server time. On Exness that is UTC; many brokers differ.
"""
import argparse
import gzip, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import MetaTrader5 as mt5
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

UTC = timezone.utc


def fetch(fn, *args):
    r = fn(*args)
    if r is None:
        raise RuntimeError(f"MT5 error {mt5.last_error()} for {args}")
    return r


def month(ym, out, SYM, tol, digits):
    y, mo = map(int, ym.split("-"))
    day, end = datetime(y, mo, 1, tzinfo=UTC), datetime(y + mo // 12, mo % 12 + 1, 1, tzinfo=UTC)
    schema = pa.schema([("time_msc", pa.timestamp("ms")), ("bid", pa.float64()),
                        ("ask", pa.float64()), ("flags", pa.uint32())])
    parts, empty, n, bad, neg, last = [], [], 0, 0, 0, 0
    bars = dict(compared=0, ohlc_diff=0, only_ticks=0, only_bars=0)
    path = out / "ticks" / f"{SYM}_ticks_{ym}.parquet"
    with pq.ParquetWriter(path, schema, compression="zstd", compression_level=9) as w:
        while day < end:
            nxt = day + timedelta(days=1)
            r = fetch(mt5.copy_ticks_range, SYM, day, nxt, mt5.COPY_TICKS_ALL)
            lo, hi = int(day.timestamp() * 1000), int(nxt.timestamp() * 1000)
            r = r[(r["time_msc"] >= lo) & (r["time_msc"] < hi)]
            if len(r) == 0:
                empty.append(day.strftime("%a %Y-%m-%d")); day = nxt; continue
            t = r["time_msc"]
            if t[0] < last or (np.diff(t) < 0).any():
                raise RuntimeError(f"{day}: ticks out of time order")
            last = int(t[-1]); n += len(r)
            w.write_table(pa.table([pa.array(t, pa.int64()).cast(schema.field(0).type), pa.array(r["bid"]),
                                    pa.array(r["ask"]), pa.array(r["flags"])], schema=schema))
            ok = (r["bid"] > 0) & (r["ask"] > 0); bad += int((~ok).sum()); r = r[ok]
            d = pd.DataFrame({"m": r["time_msc"] // 60000, "bid": r["bid"], "s": r["ask"] - r["bid"]})
            neg += int((d["s"] < 0).sum())
            g = d.groupby("m")
            p = g["bid"].agg(open="first", high="max", low="min", close="last")
            p["tick_volume"] = g.size()
            p["spread_open"], p["spread_avg"], p["spread_max"] = g["s"].first(), g["s"].mean(), g["s"].max()
            p = p.round(digits); parts.append(p)
            # Independent check: MT5's own M1 bars
            b = fetch(mt5.copy_rates_range, SYM, mt5.TIMEFRAME_M1, day, nxt - timedelta(seconds=1))
            b = pd.DataFrame(b).assign(m=lambda x: x["time"] // 60).set_index("m")
            j = p.index.intersection(b.index)
            c = ["open", "high", "low", "close"]
            bars["compared"] += len(j)
            bars["ohlc_diff"] += int(((p.loc[j, c] - b.loc[j, c]).abs() > tol).any(axis=1).sum())
            bars["only_ticks"] += len(p.index.difference(b.index))
            bars["only_bars"] += len(b.index.difference(p.index))
            day = nxt
    if not parts:
        path.unlink()
        return None
    m1 = pd.concat(parts)
    idx = m1.index.to_numpy()
    gaps = [(str(pd.Timestamp(int(a), unit="m")), int(b - a - 1)) for a, b in zip(idx[:-1], idx[1:]) if b - a > 5]
    m1.index = pd.to_datetime(m1.index, unit="m").strftime("%Y-%m-%d %H:%M:%S"); m1.index.name = "time"
    with open(out / "m1" / f"{SYM}_M1_{ym}.csv.gz", "wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as z:
        z.write(m1.to_csv(lineterminator="\n").encode())
    return dict(month=ym, ticks=n, bad=bad, negative_spread=neg, m1_rows=len(m1), first=m1.index[0], last=m1.index[-1],
                tick_file_mb=round(path.stat().st_size / 1e6, 1), empty_days=empty, vs_mt5_bars=bars, gaps_over_5min=gaps)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Export MT5 ticks and 1-minute candles")
    ap.add_argument("months", nargs="+", metavar="YYYY-MM")
    ap.add_argument("--symbol", default="XAUUSD", help="exact name in Market Watch, e.g. XAUUSDm")
    ap.add_argument("--out", default="data", help="output folder")
    ap.add_argument("--terminal", help="path to terminal64.exe, if you have several")
    args = ap.parse_args()
    out = Path(args.out)
    for s in ("ticks", "m1", "reports"):
        (out / s).mkdir(parents=True, exist_ok=True)
    if not (mt5.initialize(path=args.terminal, timeout=30000) if args.terminal else mt5.initialize(timeout=30000)):
        sys.exit(f"MT5 init failed: {mt5.last_error()}")
    try:
        info = mt5.symbol_info(args.symbol)
        if info is None:
            near = [x.name for x in mt5.symbols_get(f"*{args.symbol[:6]}*") or []]
            sys.exit(f"Symbol {args.symbol} not found. Similar names: {near}")
        mt5.symbol_select(args.symbol, True)
        for ym in args.months:
            r = month(ym, out, args.symbol, info.point * 1.5, info.digits)
            if r is None:
                print(ym, "no ticks available from this broker/server", flush=True)
                continue
            r["server"] = mt5.account_info().server
            (out / "reports" / f"{args.symbol}_{ym}.json").write_text(json.dumps(r, indent=1))
            print({k: v for k, v in r.items() if k != "gaps_over_5min"}, "gaps", len(r["gaps_over_5min"]), flush=True)
    finally:
        mt5.shutdown()
