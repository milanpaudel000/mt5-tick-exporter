# MT5 tick exporter

Save real tick history from your own MetaTrader 5 terminal before your broker removes it, and build 1-minute candles from it for backtesting.

No market data is included here. The script reads it from the broker account you are already logged in to.

## Use

Needs Windows, Python and an open, logged-in MetaTrader 5.

```
pip install -r requirements.txt
python mt5_export.py --symbol XAUUSD 2026-01 2026-02
```

Use the exact symbol name from Market Watch (for example `XAUUSDm`). See `python mt5_export.py --help` for other options.

## Output

| Folder | Content |
|---|---|
| `data/ticks/` | Ticks per month (Parquet): `time_msc, bid, ask, flags` |
| `data/m1/` | 1-minute candles (`csv.gz`): bid OHLC, tick volume, real spread |
| `data/reports/` | Tick count, empty days, gaps, and a comparison with MT5's own M1 bars |

## Good to know

- Read only: it never logs in and never sends orders.
- Times are your broker's server time. On Exness that is UTC; many brokers differ.
- Minutes without a tick have no row. Nothing is filled in.
- You only get the history your broker still offers. Demo and real servers can differ slightly.
- Check your broker's terms before you publish or sell exported data.

This is a data tool, not financial advice.
