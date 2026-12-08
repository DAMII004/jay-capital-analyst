from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sources import quotes

NY = ZoneInfo("America/New_York")
CATALYSTS = ("CPI", "Personal Income and Outlays / PCE", "Employment Situation", "FOMC decision")


def change(series, name):
    points = series.get(name, [])
    return points[-1].value - points[-2].value if len(points) >= 2 else None


def sign(value, threshold=0):
    if value is None or abs(value) <= threshold:
        return 0
    return 1 if value > 0 else -1


def latest(series, name):
    return series[name][-1].value if series.get(name) else None


def cot_percentile(points):
    if not points:
        return None
    last = points[-1]
    earlier = [p.value for p in points[:-1] if p.day >= last.day - timedelta(days=1096)]
    if len(earlier) < 145:
        return None
    return (sum(val < last.value for val in earlier)
            + sum(val == last.value for val in earlier) / 2) / len(earlier)


def signals(series):
    copper, gold = latest(series, "Copper"), latest(series, "Gold")
    return {
        "yields": -sign(change(series, "us10y"), 0.02),
        "dollar": -sign(change(series, "dollar"), 0.10),
        "credit": -sign(change(series, "credit"), 0.05),
        "copper vs gold": sign(copper - gold, 0.25) if copper is not None and gold is not None else 0,
        "USD/JPY": sign(latest(series, "USD/JPY"), 0.5),
        "oil": sign(latest(series, "Oil"), 0.5),
    }


# Factor signs represent the expected direction of the instrument when the
# named factor points toward risk-on. These are descriptive model assumptions.
WEIGHTS = {
    "NQ": (1, 1, 1, 1, 1, 0), "ES": (1, 1, 1, 1, 1, 1),
    "Gold": (1, 1, -1, -1, -1, 0), "Oil": (0, 1, 1, 1, 0, 1),
    "AUD/USD": (1, 1, 1, 1, 1, 1), "EUR/USD": (1, 1, 0, 0, 0, 0),
    "USD/JPY": (-1, -1, 1, 0, 1, 0), "BTC": (1, 1, 1, 1, 1, 0),
}
FACTOR_SERIES = {
    "yields": ("us10y",), "dollar": ("dollar",), "credit": ("credit",),
    "copper vs gold": ("Copper", "Gold"), "USD/JPY": ("USD/JPY",), "oil": ("Oil",),
}


def session_events(events, now, hours, blackout=0):
    margin = timedelta(minutes=blackout)
    end = now + timedelta(hours=hours)
    return [event for event in events if event.at - margin <= end
            and event.at + (timedelta(days=1) if event.date_only else margin) >= now]


def firm_checks(config, events, now, missing):
    firm = config["firm"]
    findings = []
    if any(value is None for value in firm.values()):
        findings.append("Firm limits or permissions are unset.")
    if missing:
        findings.append("Calendar coverage is incomplete for " + ", ".join(missing) + ".")
    ny_start = now.astimezone(NY)
    end = (now + timedelta(hours=48)).astimezone(NY)
    roll = datetime.combine(ny_start.date(), time(17), NY)
    if roll <= ny_start:
        roll += timedelta(days=1)
    if firm.get("overnight_allowed") is False and roll <= end:
        findings.append("A full hold window crosses the configured New York session boundary.")
    if firm.get("weekend_allowed") is False:
        for step in range(4):
            day = ny_start.date() + timedelta(days=step)
            boundary = datetime.combine(day, time(17), NY)
            if (day.weekday() >= 5 and day <= end.date()) or (
                day.weekday() == 4 and ny_start <= boundary <= end
            ):
                findings.append("The hold window overlaps the weekend boundary.")
                break
    if firm.get("news_trading_allowed") is False:
        for event in session_events(events, now, 48, config["news_blackout_minutes"]):
            findings.append(f"News blackout overlap for {event.title}.")
    limits = [firm.get(key) for key in ("max_daily_loss_usd", "max_drawdown_usd",
              "daily_loss_remaining_usd", "drawdown_remaining_usd")]
    risk = config.get("risk_per_trade_usd")
    if risk is None or risk <= 0 or any(limit is None or limit < risk for limit in limits):
        findings.append("Configured risk is missing or exceeds an available loss limit.")
    return findings


def ranked(series, positions, frames, events, config, now):
    active = session_events(events, now, config["hold_hours"], config["news_blackout_minutes"])
    votes = signals(series)
    results = []
    firm = config["firm"]
    for market, settings in config["markets"].items():
        weights = WEIGHTS.get(market, (1, 1, 1, 1, 1, 1))
        factors = [(name, votes[name] * weight) for name, weight in zip(votes, weights)]
        positioning = cot_percentile(positions.get(market, []))
        if positioning is not None:
            factors.append(("COT crowding", int(positioning <= 0.10) - int(positioning >= 0.90)))
        market_frames = frames[market]
        technical = [(interval, quotes.trend(market_frames[interval])) for interval in ("1d", "4h")]
        factors.extend((f"{interval} trend", trend or 0) for interval, trend in technical)
        enough = sum(len(series.get(key, [])) >= 2 for key in ("us10y", "dollar", "credit")) >= 2
        score = max(-3, min(3, sum(value for _, value in factors))) if enough else None
        avoid = [event for event in active if not event.markets or market in event.markets]
        allowed = firm.get("instruments_allowed")
        results.append({"name": market, "settings": settings, "score": score, "factors": factors,
                        "avoid": avoid, "allowed": allowed is not None and market in allowed,
                        "trend": technical, "percentile": positioning})
    return sorted(results, key=lambda row: abs(row["score"] or 0), reverse=True)


def risk_size(config, settings, findings, market):
    allowed = config["firm"].get("instruments_allowed")
    if findings or allowed is None or market not in allowed:
        return None
    risk, stop, point = (config.get("risk_per_trade_usd"), settings.get("stop_distance"),
                         settings.get("dollars_per_point"))
    if any(value is None or value <= 0 for value in (risk, stop, point)):
        return None
    return risk / (stop * point)
