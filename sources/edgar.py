from datetime import date, datetime, timedelta, timezone
import os
import time
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

from .common import Document, Point, attempt


def filings(cache, ticker, cik, headers, now):
    source = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
    recent = cache.http(f"sec-submissions-{cik}", source, headers=headers)["filings"]["recent"]
    fields = ("form", "accessionNumber", "primaryDocument", "acceptanceDateTime", "filingDate")
    sales, documents = [], {}
    found = set()
    for form, accession, primary, accepted, filed in zip(*(recent[key] for key in fields)):
        if not accepted:
            continue
        instant = datetime.fromisoformat(accepted.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            from zoneinfo import ZoneInfo
            instant = instant.replace(tzinfo=ZoneInfo("America/New_York"))
        if instant > now:
            continue
        day = date.fromisoformat(filed)
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"
        url = base + primary
        if form in ("10-K", "10-Q") and form not in found:
            found.add(form)
            def read():
                raw = cache.http(f"sec-document-{accession}", url, headers=headers, kind="text")
                soup = BeautifulSoup(raw, "html.parser")
                for node in soup.select("script, style, ix\\:hidden"):
                    node.decompose()
                return Document(day, soup.get_text(" ", strip=True), url)
            doc = attempt(f"{ticker} {form}", read)
            if doc:
                documents[f"{ticker}/{form}"] = doc
        if form == "4" and instant >= now - timedelta(days=2):
            def read_sales():
                time.sleep(0.15)
                xml_path = primary.split("/", 1)[-1] if primary.startswith("xsl") else primary
                raw = cache.http(f"sec-form4-{accession}", base + xml_path, headers=headers, kind="text")
                root = ET.fromstring(raw)
                result = []
                for txn in root.findall(".//nonDerivativeTransaction"):
                    if txn.findtext("transactionCoding/transactionCode") != "S":
                        continue
                    shares = txn.findtext("transactionAmounts/transactionShares/value")
                    price = txn.findtext("transactionAmounts/transactionPricePerShare/value")
                    transaction_day = txn.findtext("transactionDate/value")
                    if shares and price and transaction_day:
                        result.append(Point(date.fromisoformat(transaction_day), float(shares)*float(price), url))
                return result
            parsed = attempt(f"{ticker} Form 4", read_sales)
            if parsed is None:
                sales.append((ticker, None))
            elif parsed:
                sales.append((ticker, Point(max(p.day for p in parsed), sum(p.value for p in parsed), url)))
        if len(found) == 2 and instant < now - timedelta(days=2):
            break
    return sales, documents


def load(cache, watchlist, now):
    agent = os.getenv("SEC_USER_AGENT")
    if not agent:
        raise LookupError("SEC_USER_AGENT")
    headers = {"User-Agent": agent}
    mapping = cache.http("sec-tickers", "https://www.sec.gov/files/company_tickers.json", headers=headers)
    ciks = {row["ticker"]: row["cik_str"] for row in mapping.values()}
    sales, documents, missing = [], {}, []
    for ticker in watchlist:
        if ticker not in ciks:
            missing.append(ticker)
            continue
        result = attempt(f"EDGAR {ticker}", lambda: filings(cache, ticker, ciks[ticker], headers, now))
        if result is None:
            missing.append(ticker)
            continue
        sales.extend(result[0])
        documents.update(result[1])
    return sales, documents, missing
