from datetime import date, datetime, time
import re
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from .common import Document, Event, attempt

HOST = "https://www.federalreserve.gov"
CALENDAR = HOST + "/monetarypolicy/fomccalendars.htm"
NY = ZoneInfo("America/New_York")
STATEMENT = re.compile(r"/newsevents/pressreleases/monetary(\d{8})a\.htm$")


def load(cache, now):
    local = now.astimezone(NY)
    raw = cache.http("fed-calendar", CALENDAR, kind="text")
    soup = BeautifulSoup(raw, "html.parser")
    events = []
    for panel in soup.select(".panel"):
        label = panel.select_one(".panel-heading")
        match = re.search(r"(20\d\d) FOMC Meetings", label.get_text(" ", strip=True)) if label else None
        if not match:
            continue
        for row in panel.select(".fomc-meeting"):
            month = row.select_one(".fomc-meeting__month")
            days = row.select_one(".fomc-meeting__date")
            if not month or not days:
                continue
            date_parts = re.findall(r"\d+", days.get_text(strip=True))
            if not date_parts:
                continue
            month_name = month.get_text(strip=True).split("/")[-1].strip()
            try:
                month_number = datetime.strptime(month_name[:3], "%b").month
                day = date(int(match[1]), month_number, int(date_parts[-1]))
            except ValueError:
                continue
            events.append(Event(datetime.combine(day, time(14), NY), "FOMC decision", CALENDAR))
    statement_links = []
    for anchor in soup.find_all("a", href=True):
        match = STATEMENT.search(anchor["href"])
        if match and anchor.find_parent(class_="fomc-meeting") is not None:
            day = datetime.strptime(match[1], "%Y%m%d").date()
            if datetime.combine(day, time(14), NY) <= local:
                statement_links.append((day, urljoin(HOST, anchor["href"])))
    document = None
    if statement_links:
        day, source = max(statement_links)
        def read():
            raw = cache.http(f"fed-statement-{day}", source, kind="text")
            article = BeautifulSoup(raw, "html.parser").select_one("#article")
            return Document(day, article.get_text(" ", strip=True), source)
        document = attempt("Fed statement", read)
    return events, document
