from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .common import Point, attempt

CONTRACTS = {"ES": "13874A", "NQ": "209742", "AUD/USD": "232741", "EUR/USD": "099741",
             "Gold": "088691", "BTC": "133741", "Oil": "067651", "USD/JPY": "097741"}


def load(cache, now):
    result = {}
    for managed, dataset in [(False, "gpe5-46if"), (True, "72hh-3qpy")]:
        contracts = {market: code for market, code in CONTRACTS.items()
                     if (market in ("Gold", "Oil")) == managed}
        codes = ", ".join(f"'{code}'" for code in contracts.values())
        date_field = "report_date_as_yyyy_mm_dd"
        code_field = "cftc_contract_market_code"
        prefix, suffix = ("m_money", "_all") if managed else ("lev_money", "")
        long = f"{prefix}_positions_long{suffix}"
        short = f"{prefix}_positions_short{suffix}"
        source = f"https://publicreporting.cftc.gov/resource/{dataset}.json"
        rows = attempt(f"CFTC {dataset}", lambda: cache.http(
            f"cftc-{dataset}", source, params={
                "$select": ",".join((date_field, code_field, long, short)),
                "$where": f"{code_field} in ({codes}) AND {date_field} >= '2021-01-01'",
                "$order": date_field, "$limit": 10000,
            }, historical=True, replay_fetch=True), [])
        for market, code in contracts.items():
            history = []
            for row in rows:
                if row[code_field] != code:
                    continue
                day = date.fromisoformat(row[date_field][:10])
                # Tuesday snapshot, normally Friday. A full week is used in replay
                # to avoid assuming a Friday release over US holidays.
                available = datetime.combine(day + timedelta(days=7), time(15, 30),
                                             ZoneInfo("America/New_York"))
                if not cache.replay or available <= now:
                    history.append(Point(day, int(row[long]) - int(row[short]),
                                         f"{source}?{code_field}={code}"))
            result[market] = sorted(history, key=lambda point: point.day)
    return result
