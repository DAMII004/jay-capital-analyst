import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
import json
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
import requests
import yaml

from analysis import CATALYSTS, firm_checks, ranked
from report import render
from rules import evaluate_theses
from sources import cftc, crypto, earnings, edgar, fed, fred, quotes
from sources.common import Cache, Event, Point, atomic, attempt

ROOT = Path(__file__).resolve().parent
NY = ZoneInfo("America/New_York")


def collect(cache, config, now, through):
    markets = {name: settings["ticker"] for name, settings in config["markets"].items()}
    jobs = {
        "macro": (lambda: fred.load(cache, through), {}),
        "macro calendar": (lambda: fred.calendar(cache, now), []),
        "Fed calendar and statement": (lambda: fed.load(cache, now), ([], None)),
        "CFTC": (lambda: cftc.load(cache, now), {}),
        "quotes": (lambda: quotes.load(cache, {**markets, "Copper": "HG=F"}, now, through), {}),
        "EDGAR": (lambda: edgar.load(cache, config["watchlist"], now), ([], {}, config["watchlist"])),
        "earnings": (lambda: earnings.load(cache, config["watchlist"], now), None),
        "ETF flows": (lambda: crypto.flows(cache, through), []),
        "Coinglass": (lambda: crypto.metrics(cache, now), {}),
    }
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = {name: pool.submit(attempt, name, call, default)
                 for name, (call, default) in jobs.items()}
        return {name: task.result() for name, task in tasks.items()}


def manual_events(config, zone):
    result = []
    for entry in config["unlocks"]:
        at = datetime.fromisoformat(str(entry["at"]))
        if at.tzinfo is None:
            at = at.replace(tzinfo=zone)
        result.append(Event(at, entry["title"], entry["source"], tuple(entry.get("markets", []))))
    return result


def daily(now, config, theses, args, replay):
    import pandas as pd

    us_now = now.astimezone(NY)
    through = us_now.date() - timedelta(days=int(us_now.time() < time(17)))
    cache = Cache(ROOT / "data", now.date(), args.offline, replay)
    data = collect(cache, config, now, through)
    series = data["macro"]
    series.update(data["Coinglass"])
    frames = data["quotes"]
    for name in (*config["markets"], "Copper"):
        ticker = config["markets"].get(name, {}).get("ticker", "HG=F")
        frame = frames.setdefault(name, {"1d": pd.DataFrame(), "4h": pd.DataFrame()})["1d"]
        series[name] = quotes.changes(frame, quotes.url(ticker))
    yen = series.get("yen", [])
    if len(yen) >= 2 and not series["USD/JPY"]:
        recent = yen[-4:]
        series["USD/JPY"] = [Point(right.day, 100 * (right.value / left.value - 1), right.source)
                            for left, right in zip(recent, recent[1:])]
    btc = frames["BTC"]["1d"]
    if not btc.empty:
        series["btc_price"] = [Point(btc.index[-1].date(), btc.Close.iloc[-1],
                                     quotes.url(config["markets"]["BTC"]["ticker"]))]
    series["btc_flows"] = data["ETF flows"]
    sales, docs, sec_missing = data["EDGAR"]
    fed_events, statement = data["Fed calendar and statement"]
    if statement:
        docs["Fed"] = statement
    events = sorted(data["macro calendar"] + fed_events + (data["earnings"] or [])
                    + manual_events(config, now.tzinfo), key=lambda event: event.at)
    missing = [title for title in CATALYSTS if not any(
        event.title == title and event.at >= now for event in events)]
    if data["earnings"] is None:
        missing.append("watchlist earnings")
    findings = firm_checks(config, events, now, missing)
    mode = "replay" if replay else "live"
    normalized = ROOT / "data" / "observed" / mode
    prior_path = normalized / f"{now.date() - timedelta(days=1)}.json"
    previous = attempt("Previous observation snapshot", lambda: json.loads(prior_path.read_text())) if prior_path.exists() else None
    snapshot = {name: {"day": str(points[-1].day), "value": points[-1].value, "source": points[-1].source}
                for name, points in series.items() if points}
    atomic(normalized / f"{now.date()}.json", json.dumps(snapshot))
    scoreboard = evaluate_theses(theses, series, docs, cache)
    positions = {market: data["CFTC"].get(market, []) for market in config["markets"]}
    ranking = ranked(series, positions, frames, events, config, now)
    content = render(now, through, config, series, positions, frames, scoreboard, ranking,
                     events, missing, findings, sales, sec_missing, docs, replay, previous)
    path = ROOT / "reports" / f"{now.date()}.md"
    atomic(path, content)
    return path


def telegram(path):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise LookupError("Telegram destination")
    with path.open("rb") as file:
        response = requests.post(f"https://api.telegram.org/bot{token}/sendDocument",
                                 data={"chat_id": chat}, files={"document": file}, timeout=20)
        response.raise_for_status()


def main():
    parser = argparse.ArgumentParser(description="Generate the Melbourne morning macro report.")
    parser.add_argument("--backtest", nargs=2, type=date.fromisoformat, metavar=("START", "END"))
    parser.add_argument("--offline", action="store_true", help="Read existing caches only.")
    parser.add_argument("--scheduled", action="store_true", help="Run only during the Melbourne 09:00 hour.")
    parser.add_argument("--telegram", action="store_true", help="Send a live report to the configured chat.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    load_dotenv(ROOT / ".env")
    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    theses = yaml.safe_load((ROOT / "theses.yaml").read_text()) or []
    zone = ZoneInfo(config["timezone"])
    if args.backtest:
        start, end = args.backtest
        if start > end or end > datetime.now(zone).date() or args.telegram:
            parser.error("Use an ascending historical range and omit --telegram.")
        for offset in range((end - start).days + 1):
            now = datetime.combine(start + timedelta(days=offset), time(9), zone)
            print(daily(now, config, theses, args, replay=True), flush=True)
    else:
        now = datetime.now(zone)
        if args.scheduled and now.hour != 9:
            return
        path = daily(now, config, theses, args, replay=False)
        print(path, flush=True)
        if args.telegram:
            attempt("Telegram delivery", lambda: telegram(path))


if __name__ == "__main__":
    main()
