# Jay Capital Analyst Agent

The morning report combines public macro and market observations with rules in `theses.yaml`. Open `reports/YYYY-MM-DD.md` for the Melbourne session. Market scores describe observed conditions. The report includes swing levels for chart review and gives a no-trade result when the data or configured firm rules leave no cleared candidate.

## Setup

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-quotes.txt
cp .env.example .env
python run_daily.py
```

Use `requirements.txt` if you want to skip Yahoo quotes. Add credentials to `.env` as needed.

| Setting | Purpose |
| --- | --- |
| `FRED_API_KEY` | FRED observations with vintage dates and release calendar. The public CSV fallback supplies available observations without a key. |
| `OPENAI_API_KEY` | Evidence checks for filings and Fed statements. Optional `OPENAI_MODEL` defaults to `gpt-4.1-mini`. |
| `SEC_USER_AGENT` | SEC fair-access identification, such as your application name and contact email. |
| `FINNHUB_API_KEY` | Upcoming US watchlist earnings. Earnings times are treated as date-only when a precise time is unavailable. |
| `COINGLASS_API_KEY` | Binance BTC funding and open interest via CoinGlass. Access depends on the key's plan. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Optional delivery. Run `python run_daily.py --telegram` to send the Markdown report as a file. |

The Federal Reserve calendar, CFTC positioning and Farside BTC ETF flow table use public endpoints. `ANT` is a watchlist example. EDGAR coverage requires a valid SEC ticker mapping. Any failed source is logged and available sections still render. Log messages omit request URLs so API keys embedded in query strings stay out of logs.

In `config.yaml`, enter verified firm restrictions, dollar loss limits and remaining loss capacity, the risk per trade, and the actual dollars per point and stop distance for each instrument. Values start blank. The report gates sizing on eligibility, event coverage and risk checks. It shows raw units from `risk ÷ (stop distance × dollars per point)`. Contract or lot increments are instrument-specific. Add confirmed unlocks with timestamps, issuer links and affected markets. Overnight and weekend checks use 17:00 New York boundaries. Review those against the firm's definition before using the report's clearance.

## Melbourne morning schedule

On a machine with cron and a whole-hour time zone, add this entry using `crontab -e` and replace the absolute paths. The program's Melbourne hour check selects the 09:00 run in both AEST and AEDT. Keep the machine awake and connected at that time.

```cron
0 * * * * cd /absolute/path/to/project && /absolute/path/to/project/.venv/bin/python run_daily.py --scheduled >> /absolute/path/to/project/jay-cron.log 2>&1
```

Append `--telegram` to the scheduled command if you have configured delivery. Raw provider responses and normalized snapshots are stored under `data/`. Preserve this directory between runs for daily comparisons and offline use.

## Cloud schedule (GitHub Actions)

`.github/workflows/daily-report.yml` runs the report every day at 22:00 UTC: 09:00 Melbourne during daylight saving (Oct–Apr) and 08:00 during standard time. No computer has to stay awake. GitHub may start scheduled runs up to about 30 minutes late.

1. In the repo, open **Settings → Secrets and variables → Actions → New repository secret** and add the keys you use: `FRED_API_KEY`, `SEC_USER_AGENT`, `OPENAI_API_KEY`, `FINNHUB_API_KEY`, `COINGLASS_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. Missing keys are fine, because those sections show as unavailable.
2. Optional: under the **Variables** tab, add `OPENAI_MODEL`.
3. Open **Actions → Daily report → Run workflow** to test it now.
4. Each run sends the report to Telegram (if configured) and keeps it as a downloadable artifact for 90 days. `data/` is carried between runs through the Actions cache, so daily comparisons keep working.

Keys live only in GitHub secrets, never in the repo. This repo is public, so consider making it private so that your theses and reports aren't visible to others.

## Add or edit a thesis

Add a list item to `theses.yaml`. The numeric evaluator accepts named series, numbers, arithmetic, comparisons, and two functions. Unknown inputs return UNCLEAR.

```yaml
- id: funding-stress
  story: Credit is showing early signs of funding stress.
  supports:
    - "delta('credit', 20) > 0.5"
  breaks:
    - "delta('credit', 20) < -0.25"
    - text: "Does the Fed explicitly say financial conditions have eased?"
      documents: [Fed]
```

- `delta('credit', 20)` compares the latest observation with the last on or before 20 calendar days earlier. Yield and spread differences are in percentage points.
- `falling('core_pce', 2)` checks two successive lower core PCE observations. Use `core_pce_yoy` to test the annual inflation rate instead of the price level.
- Macro names are in `sources/fred.py`. Additional rule inputs include `cpi_yoy`, `core_pce_yoy`, `btc_price`, `btc_flows` and quoted daily returns such as `Gold`. Names containing punctuation can be passed to the functions as strings.
- Document selectors include `Fed`, a ticker such as `MSFT` for its available reports, or an exact key such as `MSFT/10-Q`. The OpenAI check uses a bounded document excerpt and accepts YES or NO only when its evidence quote appears verbatim and the source URL matches. Use UNCLEAR as the expected outcome for evidence beyond the excerpt.
- Any confirmed break makes the thesis BREAKING. A confirmed support with all break rules resolved NO makes it HOLDING. Other cases are WEAKENING. The scoreboard shows the individual outcomes so missing data is visible.

## Historical replay

```sh
python run_daily.py --backtest 2024-08-01 2024-08-10
python run_daily.py --backtest 2024-08-01 2024-08-10 --offline
```

Replay evaluates each date at 09:00 Melbourne and writes one Markdown report per day. The August 2024 run should show both the USD/JPY drop and the high-yield spread jump during the unwind. The offline command requires a populated cache.

Use the replay to inspect how the rules respond to historical observations. FRED uses an as-of vintage when the API can provide it. The public CSV fallback can include revisions, uses conservative publication lags, and may use retrospective H.10 FX observations if quote data is unavailable. CFTC replay uses a conservative one-week availability lag from the Tuesday observation. Calendars, EDGAR, Farside and CoinGlass require appropriate archived snapshots to contribute to past reports. Yahoo limits its hourly history and continuous futures levels can differ from a specific contract. The report uses completed UTC-aligned 4H buckets built from hourly data and marks unavailable levels when history is absent.

The tide uses six signed inputs. Market ranking applies instrument-specific directions to those inputs, adds daily and 4H swing trends and a contrarian COT crowding vote, and caps the total at ±3. See `analysis.py` for the vote thresholds and weights. COT uses leveraged money for financial futures and managed money for commodity futures. A swing needs two bars on each side. An untested swing has had no later touch in the scan window. You supply the chart interpretation.
