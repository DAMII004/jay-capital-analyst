from datetime import timedelta
from html import escape

from analysis import CATALYSTS, FACTOR_SERIES, change, cot_percentile, latest, risk_size, signals
from sources import quotes
from sources.common import Document

UNAVAILABLE = "Data unavailable"


def cite(source, day):
    return f"[as of {day}](<{source}>)"


def value(point, unit=""):
    return f"{point.value:,.4f}".rstrip("0").rstrip(".") + unit + " " + cite(point.source, point.day)


def refs(series, keys, count=1):
    return " ".join(dict.fromkeys(cite(p.source, p.day) for key in keys
                                  for p in series.get(key, [])[-count:]))


def event_line(event, tz):
    if event.date_only:
        start = event.at.astimezone(tz)
        end = (event.at + timedelta(days=1, seconds=-1)).astimezone(tz)
        when = f"{start:%b %d}–{end:%b %d} Melbourne (US date only)"
    else:
        when = event.at.astimezone(tz).strftime("%a %b %d %H:%M %Z")
    return f"{when} · {event.title} [source](<{event.source}>)"


def render(now, through, config, series, positions, frames, theses, ranked, events,
           calendar_missing, findings, sales, sec_missing, docs, replay, previous):
    day = now.date()
    output = [f"# Jay Capital Morning Report · {day}", ""]
    if replay:
        output.extend(["Historical replay. Archived releases are used when available. Public "
                       "series fallback can contain later revisions, and USD/JPY may use "
                       "retrospective H.10 observations. Absence of an archived calendar does "
                       "not establish a clear event window.", ""])
    def section(title):
        output.extend(("", f"## {title}", ""))

    def bullet(text):
        output.append(f"- {text}")

    settings = config["thresholds"]
    votes = signals(series)
    score = sum(votes.values())
    coverage = sum(len(series.get(name, [])) >= 2 for name in ("us10y", "dollar", "credit"))
    tide = ("Risk-on" if score >= 2 else "Risk-off" if score <= -2 else "Mixed") if coverage >= 2 else UNAVAILABLE
    section("1. Tide")
    output.append(f"**{tide}.** Vote +1 for falling yields, a softer dollar, tighter credit, "
                  "copper outperforming gold, a stronger USD/JPY or higher oil. Reverse each "
                  "vote for the opposite move. Net ±2 sets the tide, otherwise mixed. "
                  "At least two core inputs need coverage.")
    output.append("")
    for name, vote in votes.items():
        required = FACTOR_SERIES[name]
        count = 2 if name in ("yields", "dollar", "credit") else 1
        if all(len(series.get(key, [])) >= count for key in required):
            bullet(f"{name} {vote:+d} · " + " · ".join(value(series[key][-1]) for key in required)
                   + (" " + " ".join(cite(series[key][-2].source, series[key][-2].day)
                                     for key in required) if count == 2 else ""))
        else:
            bullet(f"{name} · {UNAVAILABLE}")
    output.append("")
    for label, key in [("US 2Y (%)", "us2y"), ("10Y minus 2Y (pt)", "curve")]:
        bullet(f"{label} · " + (value(series[key][-1]) if series.get(key) else UNAVAILABLE))

    section("2. Changes since yesterday")
    printed = False
    for name, threshold in settings.items():
        if name == "quote_pct":
            continue
        points = series.get(name, [])
        baseline = (previous or {}).get(name)
        if not points:
            continue
        point = points[-1]
        if baseline:
            delta = point.value - baseline["value"]
            reference = cite(baseline["source"], baseline["day"])
        elif len(points) >= 2 and point.day >= through - timedelta(days=1):
            delta = change(series, name)
            reference = cite(points[-2].source, points[-2].day)
        else:
            continue
        if abs(delta) >= threshold:
            bullet(f"{name} {delta:+.2f} pt shift {reference} · latest {value(point)}")
            printed = True
    for name in (*config["markets"], "Copper"):
        points = series.get(name, [])
        baseline = (previous or {}).get(name)
        fresh = points and (str(points[-1].day) != baseline["day"] if baseline
                            else points[-1].day >= through - timedelta(days=1))
        if fresh and abs(points[-1].value) >= settings["quote_pct"]:
            bullet(f"{name} daily move {value(points[-1], '%')}")
            printed = True
    if not printed:
        bullet("No newly dated moves cleared thresholds in the available feeds."
               if any(series.values()) else UNAVAILABLE)
    missing = [name for name in settings if name != "quote_pct" and not series.get(name)]
    missing.extend(name for name in (*config["markets"], "Copper") if not series.get(name))
    if missing:
        bullet(f"{UNAVAILABLE} · " + ", ".join(missing))
    output.append("")
    for label, name, default_unit in [
        ("CPI YoY", "cpi_yoy", "%"), ("Core PCE YoY", "core_pce_yoy", "%"),
        ("Unemployment", "unemployment", "%"), ("BTC spot (USD)", "btc_price", ""),
        ("BTC funding (%), Binance", "BTC funding (%), Binance", "%"),
        ("BTC open interest (USD), Binance", "BTC open interest (USD), Binance", ""),
        ("BTC spot ETF net flows (USD millions)", "btc_flows", ""),
    ]:
        bullet(f"{label} · " + (value(series[name][-1], default_unit) if series.get(name) else UNAVAILABLE))

    section("3. Thesis scoreboard")
    for thesis, verdict, groups in theses:
        output.append(f"**{thesis['id']} · {verdict}** — {thesis.get('story', '')}")
        for name, checks in groups.items():
            for rule, status, evidence in checks:
                line = f"{name} · **{status}** · {rule}"
                if evidence and isinstance(evidence[0][0], Document):
                    for doc, _, quote in evidence[:2]:
                        line += f' · “{escape(quote)}” {cite(doc.source, doc.day)}'
                else:
                    line += "".join(f" · {key} {value(point)}" for key, point in evidence)
                bullet(line)
        if thesis.get("watch_dates"):
            bullet("Watch notes · " + ", ".join(str(note) for note in thesis["watch_dates"])
                   + f" {cite('../theses.yaml', day)}")
        output.append("")
    bullet("WEAKENING also covers insufficient evidence to establish that a thesis is holding.")
    for name, doc in sorted(docs.items()):
        bullet(f"{name} {cite(doc.source, doc.day)}")
    if "Fed" not in docs:
        bullet(f"Latest Fed statement · {UNAVAILABLE}")
    missing_filings = [f"{ticker}/{form}" for ticker in config["watchlist"] for form in ("10-K", "10-Q")
                       if f"{ticker}/{form}" not in docs]
    if missing_filings:
        bullet(f"Latest filings · {UNAVAILABLE} for " + ", ".join(missing_filings))

    section("4. Red flags")
    for name, label in (("credit", "High-yield spread jump"), ("curve", "Yield-curve move")):
        delta = change(series, name)
        if delta is None:
            bullet(f"{label} · {UNAVAILABLE}")
        else:
            hit = (delta if name == "credit" else abs(delta)) >= settings[name]
            bullet(f"{'**FLAG**' if hit else 'Clear on latest observation'} · "
                   f"{label} {delta:+.2f} pt {refs(series, (name,), 2)}")
    yen = latest(series, "USD/JPY")
    bullet(f"{'**FLAG**' if yen < -1 else 'Clear on latest observation'} · "
           f"USD/JPY daily move {value(series['USD/JPY'][-1], '%')}" if yen is not None
           else f"USD/JPY daily move · {UNAVAILABLE}")
    big_sales = [(name, point) for name, point in sales
                 if point is not None and point.value >= config["insider_sale_usd"]]
    for name, point in big_sales:
        bullet(f"**FLAG** · {name} disclosed sale value USD {value(point)}")
    failed_sales = set(sec_missing) | {name for name, point in sales if point is None}
    if failed_sales:
        bullet(f"Form 4 coverage · {UNAVAILABLE} for " + ", ".join(sorted(failed_sales)))
    if not big_sales and len(failed_sales) < len(config["watchlist"]):
        bullet("No large sales among successfully checked recent Form 4 filings.")
    for name, points in positions.items():
        percentile = cot_percentile(points)
        if percentile is None or len(points) < 2:
            bullet(f"{name} COT · {UNAVAILABLE} or insufficient history")
            continue
        last, prior = points[-1], points[-2]
        flag = "**FLAG** · " if percentile <= 0.10 or percentile >= 0.90 else ""
        bullet(f"{flag}{name} COT net {value(last)} · weekly {last.value-prior.value:+,.0f} "
               f"{cite(prior.source, prior.day)} · {percentile:.0%} three-year percentile")

    section("5. Market ranking")
    for row in ranked:
        name, score = row["name"], row["score"]
        active = [(factor, vote) for factor, vote in row["factors"] if vote]
        contributors = []
        for factor, vote in active:
            if factor in FACTOR_SERIES:
                links = refs(series, FACTOR_SERIES[factor], 2 if factor in ("yields", "dollar", "credit") else 1)
            elif factor == "COT crowding":
                last = positions[name][-1]
                links = cite(last.source, last.day)
            else:
                data = frames[name][factor.split()[0]]
                links = cite(quotes.url(row["settings"]["ticker"]), data.index[-1].date())
            contributors.append(f"{factor} {'↑' if vote > 0 else '↓'} {links}")
        direction = "long tilt" if (score or 0) > 0 else "short tilt" if (score or 0) < 0 else "neutral"
        display = f"{direction} {score:+d}" if score is not None else UNAVAILABLE
        notes = []
        if row["avoid"]:
            notes.append("**avoid** · " + ", ".join(
                f"{event.title} {cite(event.source, event.at.astimezone(now.tzinfo).date())}"
                for event in row["avoid"]))
        if not row["allowed"]:
            notes.append("firm eligibility unconfirmed or restricted")
        if score is not None:
            if contributors:
                notes.append(", ".join(contributors[:3]))
            else:
                notes.append("no directional votes " + refs(series, ("us10y", "dollar", "credit"), 2))
        bullet(f"**{name}** {display}" + (" · " + " · ".join(notes) if notes else ""))

    candidates = [row for row in ranked if row["score"] and not row["avoid"]]
    cleared = [row for row in candidates if row["allowed"] and not findings]
    top = (cleared or candidates)[:3]
    if top:
        output.append("")
        output.append("**Strongest observed tilts** · " + ", ".join(row["name"] for row in top) + ".")
    if not cleared:
        output.append("**No trade.** The available data and configured rules do not clear a candidate.")

    section("6. Swing watchlist")
    for row in top:
        name = row["name"]
        output.append(f"**{name}**")
        pools = quotes.levels(frames[name], quotes.url(row["settings"]["ticker"]), day)
        for label in ("Previous day high", "Previous day low", "Previous week high",
                      "Previous week low", "Untested 4H high", "Untested 4H low"):
            bullet(f"{label} · " + (value(pools[label]) if label in pools else UNAVAILABLE))
        output.append("")
    if not top:
        bullet(f"{UNAVAILABLE} · no unflagged directional candidates.")

    section("7. Prop firm check")
    for message in findings:
        links = " ".join(cite(event.source, event.at.astimezone(now.tzinfo).date())
                         for event in events if message == f"News blackout overlap for {event.title}.")
        bullet(f"{message} {cite('../config.yaml', day)} {links}".rstrip())
    if not findings:
        bullet(f"No configured rule conflicts detected in the next 48 hours. {cite('../config.yaml', day)}")
    for row in ranked:
        size = risk_size(config, row["settings"], findings or row["avoid"], row["name"])
        size_label = f"{size:,.6f} raw units {cite('../config.yaml', day)}" if size is not None else "unavailable"
        bullet(f"{row['name']} size · {size_label}")

    section("8. Calendar")
    end = now + timedelta(days=7)
    upcoming = [event for event in events if event.at >= now
                or (event.date_only and event.at + timedelta(days=1) > now)]
    week = [event for event in upcoming if event.at < end]
    for event in week:
        bullet(event_line(event, now.tzinfo))
    if not week:
        bullet("No events found in the available calendars." if upcoming else UNAVAILABLE)
    for catalyst in CATALYSTS:
        event = next((event for event in upcoming if event.title == catalyst), None)
        if event is None:
            bullet(f"Next {catalyst} · {UNAVAILABLE}")
        elif event not in week:
            bullet("Next " + event_line(event, now.tzinfo))
    if calendar_missing:
        bullet(f"{UNAVAILABLE} · " + ", ".join(calendar_missing))

    section("9. Questions for me")
    bullet("Does the chart show a confirmed sweep and structure shift at a level you marked?")
    bullet("Which thesis judgment needs information beyond the documents available today?")
    if findings:
        bullet("Which firm limits, permissions or calendar gaps need checking before the next session?")
    return "\n".join(output) + "\n"
