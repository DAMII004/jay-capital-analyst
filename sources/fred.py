import csv
from datetime import date, timedelta
from io import StringIO
import os
from zoneinfo import ZoneInfo

from .common import Event, Point, attempt

SERIES = {
    "us2y": ("DGS2", 0), "us10y": ("DGS10", 0), "curve": ("T10Y2Y", 0),
    "dollar": ("DTWEXBGS", 7), "credit": ("BAMLH0A0HYM2", 1),
    "cpi": ("CPIAUCSL", 45), "core_pce": ("PCEPILFE", 65),
    "unemployment": ("UNRATE", 40), "yen": ("DEXJPUS", 7),
    "real10y": ("DFII10", 0),
}
NY = ZoneInfo("America/New_York")
API = "https://api.stlouisfed.org/fred"


def series(cache, name, through):
    code, lag = SERIES[name]
    source = f"https://fred.stlouisfed.org/series/{code}"
    vintage = through
    key = os.getenv("FRED_API_KEY")
    rows = None
    if key:
        rows = attempt(f"FRED API {code}", lambda: cache.http(
            f"fred-vintage-{code}-{vintage}", f"{API}/series/observations",
            params={"series_id": code, "api_key": key, "file_type": "json",
                    "realtime_start": vintage.isoformat(), "realtime_end": vintage.isoformat(),
                    "observation_end": through.isoformat(), "sort_order": "desc", "limit": 1500},
            replay_fetch=True,
        )["observations"])
    cutoff = through
    if rows is None:
        raw = cache.http(f"fred-csv-{code}", "https://fred.stlouisfed.org/graph/fredgraph.csv",
                         params={"id": code, "cosd": "2019-01-01"}, kind="text",
                         historical=True, replay_fetch=True)
        rows = [{"date": next(iter(record.values())), "value": record[code]}
                for record in csv.DictReader(StringIO(raw))]
        if cache.replay:
            # Revised-series fallback. Conservative publication lags for slow series.
            cutoff -= timedelta(days=lag)
            if name == "yen":
                # Use the H.10 observation as a retrospective FX proxy when quotes are missing.
                cutoff = through - timedelta(days=1)
    return sorted((Point(date.fromisoformat(row["date"]), float(row["value"]), source)
                   for row in rows if row["value"] not in (".", "")
                   and date.fromisoformat(row["date"]) <= cutoff), key=lambda point: point.day)


def load(cache, through):
    result = {name: attempt(f"FRED {name}", lambda: series(cache, name, through), [])
              for name in SERIES}
    for name in ("core_pce", "cpi"):
        history = result[name]
        prior = {(p.day.year, p.day.month): p.value for p in history}
        result[f"{name}_yoy"] = [
            Point(p.day, 100 * (p.value / prior[p.day.year - 1, p.day.month] - 1), p.source)
            for p in history if prior.get((p.day.year - 1, p.day.month))
        ]
    return result


def calendar(cache, now):
    key = os.getenv("FRED_API_KEY")
    if not key:
        raise LookupError("FRED_API_KEY")
    from datetime import datetime, time
    events = []
    for identifier, title in [(10, "CPI"), (54, "Personal Income and Outlays / PCE"), (50, "Employment Situation")]:
        def fetch():
            return cache.http(
                f"fred-calendar-{identifier}", f"{API}/release/dates",
                params={"api_key": key, "file_type": "json", "release_id": identifier,
                        "include_release_dates_with_no_data": "true", "sort_order": "desc", "limit": 100},
            )["release_dates"]
        for record in attempt(f"FRED calendar {title}", fetch, []):
            day = date.fromisoformat(record["date"])
            events.append(Event(datetime.combine(day, time(8, 30), NY), title,
                                f"https://fred.stlouisfed.org/releases/calendar?rid={identifier}"))
    return events
