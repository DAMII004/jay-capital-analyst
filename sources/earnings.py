from datetime import date, datetime, time, timedelta
import os
from zoneinfo import ZoneInfo

from .common import Event

NY = ZoneInfo("America/New_York")


def load(cache, watchlist, now):
    token = os.getenv("FINNHUB_API_KEY")
    if not token:
        raise LookupError("FINNHUB_API_KEY")
    start = now.astimezone(NY).date()
    raw = cache.http("finnhub-earnings", "https://finnhub.io/api/v1/calendar/earnings",
                     params={"from": str(start), "to": str(start + timedelta(days=14)), "token": token})
    return [Event(datetime.combine(date.fromisoformat(row["date"]), time(0), NY),
                  f"{row['symbol']} earnings ({row.get('hour') or 'time unconfirmed'})",
                  "https://finnhub.io/calendar/earnings", ("NQ", "ES"), True)
            for row in raw["earningsCalendar"] if row["symbol"] in watchlist]
