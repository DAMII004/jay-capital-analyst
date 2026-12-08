from datetime import date, timedelta
from urllib.parse import quote
import pandas as pd

from .common import attempt, Point


def url(ticker):
    return "https://finance.yahoo.com/quote/" + quote(ticker, safe="")


def load(cache, markets, now, through):
    def fetch(ticker, interval, year):
        import yfinance as yf
        ticker_data = yf.Ticker(ticker)
        if cache.replay:
            start = date(year, 1, 1) - timedelta(days=400 if interval == "1d" else 45)
            end = min(date(year + 1, 1, 3), date.today() + timedelta(days=1))
            kwargs = {"start": str(start), "end": str(end)} if interval == "1d" else {"period": "730d"}
        else:
            kwargs = {"period": "2y"} if interval == "1d" else {"period": "730d"}
        bar_interval = interval if interval == "1d" else "1h"
        frame = ticker_data.history(interval=bar_interval, timeout=10, auto_adjust=False, **kwargs)
        if frame.empty:
            raise LookupError(ticker)
        frame = frame[["Open", "High", "Low", "Close"]].copy()
        if interval == "1d":
            if ticker.endswith(("=X", "-USD")):
                frame["available_at"] = (frame.index.normalize() + pd.DateOffset(days=1)).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
            frame.index = pd.to_datetime(frame.index.date, utc=True)
        return frame.to_json(orient="split", date_format="iso")

    frames = {}
    for market, ticker in markets.items():
        entries = {}
        for interval in ("1d", "4h"):
            def read():
                import io
                version = "-v2" if interval == "1d" else ""
                current = f"yahoo-{ticker}-{interval}{version}"
                key = f"{current}-{through.year}" if cache.replay and interval == "1d" else current
                raw = cache.get(key, lambda: fetch(ticker, interval, through.year),
                                historical=True, replay_fetch=True)
                frame = pd.read_json(io.StringIO(raw), orient="split")
                frame.index = pd.to_datetime(frame.index, utc=True)
                frame = frame.sort_index()
                if interval == "4h":
                    frame = frame[frame.index + pd.Timedelta(hours=1) <= now]
                    frame = frame.resample("4h").agg(
                        {"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
                    return frame[frame.index + pd.Timedelta(hours=4) <= now]
                if "available_at" in frame.columns:
                    frame = frame[pd.to_datetime(frame.pop("available_at"), utc=True) <= now]
                return frame[frame.index.date <= through].dropna()
            entries[interval] = attempt(f"Yahoo {market} {interval}", read, pd.DataFrame())
        frames[market] = entries
    return frames


def changes(frame, source, limit=3):
    return [Point(index.date(), value, source)
            for index, value in (100 * frame.Close.pct_change()).dropna().tail(limit).items()] if not frame.empty else []


def swings(frame, width=2):
    highs, lows = [], []
    for i in range(width, len(frame) - width):
        row = frame.iloc[i]
        surrounding = frame.iloc[i-width:i+width+1].drop(frame.index[i])
        if row.High > surrounding.High.max():
            highs.append((i, row.High))
        if row.Low < surrounding.Low.min():
            lows.append((i, row.Low))
    return highs, lows


def trend(frame):
    if frame.empty:
        return None
    highs, lows = swings(frame.tail(100))
    if min(len(highs), len(lows)) < 2:
        return None
    if highs[-1][1] > highs[-2][1] and lows[-1][1] > lows[-2][1]:
        return 1
    if highs[-1][1] < highs[-2][1] and lows[-1][1] < lows[-2][1]:
        return -1
    return 0


def levels(frames, source, through):
    daily, intraday = frames["1d"], frames["4h"]
    result = {}
    if not daily.empty:
        row = daily.iloc[-1]
        result.update({"Previous day high": Point(row.name.date(), row.High, source),
                       "Previous day low": Point(row.name.date(), row.Low, source)})
        monday = pd.Timestamp(through) - pd.Timedelta(days=through.weekday())
        previous_week = daily.loc[(daily.index.tz_localize(None) >= monday - pd.Timedelta(days=7))
                                  & (daily.index.tz_localize(None) < monday)]
        if not previous_week.empty:
            result.update({"Previous week high": Point(previous_week.High.idxmax().date(), previous_week.High.max(), source),
                           "Previous week low": Point(previous_week.Low.idxmin().date(), previous_week.Low.min(), source)})
    if not intraday.empty:
        intraday = intraday.tail(720)
        highs, lows = swings(intraday)
        last = intraday.Close.iloc[-1]
        above = [(value, i) for i, value in highs if value > last and intraday.High.iloc[i+1:].max() < value]
        below = [(value, i) for i, value in lows if value < last and intraday.Low.iloc[i+1:].min() > value]
        for name, pool, choose in [("Untested 4H high", above, min), ("Untested 4H low", below, max)]:
            if pool:
                value, i = choose(pool)
                result[name] = Point(intraday.index[i].date(), value, source)
    return result
