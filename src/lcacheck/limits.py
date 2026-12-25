"""How many files may be read: per address and per day. Counts only, in memory, one set per server instance.

Every request to the reading service takes one from the day's total, retries included. The time of each read is dropped
about 10 minutes after that read. Each address with its number of reads for the day, and the total for everyone, are kept
until midnight UTC. A timer drops them, so nothing waits for the next visitor. Nothing is written to disk. A host may pause an idle server; the timer then runs when the server wakes, and so does
the sweep at the start of every request.
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timezone

BURST = (20, 600)  # reads per address in this many seconds
ADDRESS_DAY = 25  # reads per address per UTC day
DAY = 15  # requests to the reading service per UTC day
BUSY_DAYS = ("2027-03-12", "2027-04-09", 60)  # first day, last day, and the total on each of them
FILE_FAULT_MOST = 2  # requests counted for one read that failed because of the file itself
MAX_DAY = 1000  # NEBIUS_DAILY_READS may set the total to this at most; 0 turns reading off

_lock = threading.RLock()
_hits: dict[str, list[float]] = {}  # address -> times, 10 minutes
_day: dict = {"date": "", "total": 0, "addresses": {}}
_timer: threading.Timer | None = None


def _date(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).date().isoformat()


def day_total(date: str) -> int:
    raw = os.environ.get("NEBIUS_DAILY_READS", "")
    if re.fullmatch(r"[0-9]{1,4}", raw) and int(raw) <= MAX_DAY:
        return int(raw)
    first, last, total = BUSY_DAYS
    return total if first <= date <= last else DAY


def sweep() -> None:
    """Drop everything that is past its time, and set the timer for whatever is left."""
    global _timer
    with _lock:
        now = time.time()
        for ip in list(_hits):
            _hits[ip] = [t for t in _hits[ip] if now - t < BURST[1]]
            if not _hits[ip]:
                del _hits[ip]
        if _day["date"] != _date(now):
            _day.update(date=_date(now), total=0, addresses={})
        if _timer:
            _timer.cancel()
            _timer = None
        due = [times[0] + BURST[1] for times in _hits.values()]
        if _day["addresses"]:
            due.append((now // 86400 + 1) * 86400)
        if due:
            _timer = threading.Timer(max(0.0, min(due) - now) + 0.05, sweep)
            _timer.daemon = True
            _timer.start()


def take(ip: str) -> str | None:
    """Count one read for this address. Returns why not: "burst", "address_day" or "day"; None if it may go ahead."""
    with _lock:
        sweep()
        if len(_hits.get(ip, [])) >= BURST[0]:
            return "burst"
        if _day["addresses"].get(ip, 0) >= ADDRESS_DAY:
            return "address_day"
        if not take_retry():
            return "day"
        _hits.setdefault(ip, []).append(time.time())
        _day["addresses"][ip] = _day["addresses"].get(ip, 0) + 1
        sweep()
        return None


def take_retry() -> bool:
    """Count one more request to the reading service. False if the day's total is used up."""
    with _lock:
        sweep()
        if _day["total"] >= day_total(_day["date"]):
            return False
        _day["total"] += 1
        return True


def today() -> str:
    return _day["date"]


def give_back(requests: int, date: str) -> None:
    """After a read that failed because of the file: count no more than FILE_FAULT_MOST of its requests."""
    with _lock:
        if _day["date"] == date:  # yesterday's are gone already
            _day["total"] = max(0, _day["total"] - max(0, requests - FILE_FAULT_MOST))


def reset() -> None:
    with _lock:
        _hits.clear()
        _day.update(date="", total=0, addresses={})
        sweep()
