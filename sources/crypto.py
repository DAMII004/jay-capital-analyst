from datetime import date, datetime, timezone
import os
import re

from bs4 import BeautifulSoup

from .common import Point, attempt

FARSIDE = "https://farside.co.uk/btc/"
COINGLASS = "https://www.coinglass.com/Bitcoin"


def flows(cache, through):
    raw = cache.http("farside-btc", FARSIDE, kind="text")
    soup = BeautifulSoup(raw, "html.parser")
    points = []
    for table in soup.find_all("table"):
        if "total" not in table.get_text(" ", strip=True).lower():
            continue
        for row in table.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in row.find_all("td")]
            if len(cells) < 3 or not re.fullmatch(r"\d{1,2} [A-Za-z]{3} 20\d\d", cells[0]):
                continue
            day = datetime.strptime(cells[0], "%d %b %Y").date()
            total = cells[-1].replace(",", "").replace("(", "-").replace(")", "")
            if re.fullmatch(r"-?\d+(?:\.\d+)?", total) and day <= through:
                points.append(Point(day, float(total), FARSIDE))
    return sorted({point.day: point for point in points}.values(), key=lambda p: p.day)


def metrics(cache, now):
    key = os.getenv("COINGLASS_API_KEY")
    if not key:
        raise LookupError("COINGLASS_API_KEY")
    headers = {"CG-API-KEY": key}
    endpoints = {
        "BTC funding (%), Binance": ("funding-rate/history", "close"),
        "BTC open interest (USD), Binance": ("open-interest/history", "close"),
    }
    output = {}
    for label, (endpoint, field) in endpoints.items():
        def read():
            payload = cache.http(f"coinglass-{endpoint}", f"https://open-api-v4.coinglass.com/api/futures/{endpoint}",
                                 headers=headers, params={"exchange": "Binance", "symbol": "BTCUSDT",
                                                           "interval": "1d", "limit": 5, "unit": "usd"})
            rows = payload["data"]
            return sorted((Point(datetime.fromtimestamp(int(row["time"]) / 1000, timezone.utc).date(),
                                 float(row[field]), COINGLASS) for row in rows
                           if datetime.fromtimestamp(int(row["time"]) / 1000, timezone.utc).date() < now.date()),
                          key=lambda point: point.day)
        output[label] = attempt(label, read, [])
    return output
