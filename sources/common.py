from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests


@dataclass(frozen=True)
class Point:
    day: date
    value: float
    source: str


@dataclass(frozen=True)
class Event:
    at: datetime
    title: str
    source: str
    markets: tuple = ()
    date_only: bool = False


@dataclass(frozen=True)
class Document:
    day: date
    text: str
    source: str


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
        file.write(content)
    os.replace(file.name, path)


def attempt(label, call, default=None):
    try:
        return call()
    except Exception as exc:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        logging.warning("%s unavailable (%s%s)", label, type(exc).__name__, f", HTTP {status}" if status else "")
        return default


class Cache:
    def __init__(self, root, snapshot, offline=False, replay=False):
        self.root = Path(root)
        self.snapshot = snapshot
        self.offline = offline
        self.replay = replay

    def get(self, key, fetch, historical=False, replay_fetch=False, reuse=False):
        digest = sha256(key.encode()).hexdigest()
        archive = self.root / digest
        target = archive / f"{self.snapshot}.json"
        if target.exists():
            return json.loads(target.read_text())
        if ((self.replay and historical) or reuse) and archive.exists():
            candidates = sorted(archive.glob("*.json"), reverse=True)
            for path in candidates:
                if historical or path.stem <= str(self.snapshot):
                    return json.loads(path.read_text())
        if not self.offline and (not self.replay or replay_fetch):
            try:
                payload = fetch()
            except Exception:
                if not historical or not archive.exists():
                    raise
                candidates = sorted(archive.glob("*.json"), reverse=True)
                if not candidates:
                    raise
                logging.warning("Historical provider refresh failed; using cached response")
                return json.loads(candidates[0].read_text())
            atomic(target, json.dumps(payload))
            return payload
        if archive.exists():
            candidates = sorted(archive.glob("*.json"), reverse=True)
            for path in candidates:
                if historical or path.stem <= str(self.snapshot):
                    return json.loads(path.read_text())
        raise LookupError(key)

    def http(self, key, url, *, params=None, headers=None, kind="json",
             historical=False, replay_fetch=False):
        def fetch():
            response = requests.get(url, params=params, headers=headers, timeout=(5, 15))
            response.raise_for_status()
            return response.json() if kind == "json" else response.text

        return self.get(key, fetch, historical, replay_fetch)


def utc_now():
    return datetime.now(timezone.utc)
