"""Council votes from the City Clerk's Council Vote Verification System (cityclerk.lacity.org/cvvs).

A search returns at most 500 items, and the plain-text export (resultsreport.cfm) reflects the last
search in the same session. So: search a date window; if it hits the cap, split it; else save the
export. Raw files: data/raw/cvvs/reports/<start>_<end>.txt (one per window, unchanged).
Each item has council file, meeting date, item number, ayes/noes/absent counts, district and text.
"""
from __future__ import annotations

import datetime as dt
import re
import urllib.parse

from . import jobs, raw
from .http import Client

BASE = "https://cityclerk.lacity.org/cvvs/search/"
FIRST_MEETING = dt.date(2003, 7, 1)
ALL = "'All'"
SOURCE = "cvvs/reports"


class Capped(Exception):
    pass


def _form(start: dt.date, end: dt.date) -> bytes:
    f = {"sessiondate": ALL, "startdate": start.strftime("%m/%d/%Y"), "enddate": end.strftime("%m/%d/%Y"),
         "type": ALL, "cfn": "", "relevant_cd": ALL, "member_new": ALL, "member_old": ALL, "vote": ALL,
         "description": ""}
    return urllib.parse.urlencode(f).encode()


def count_items(report: str) -> int:
    return len(re.findall(r"^Council File #:\s*\S", report, re.M)) - 1  # minus the search-parameters header


def fetch_window(client: Client, start: dt.date, end: dt.date) -> int:
    page = client.get(BASE + "results.cfm", data=_form(start, end))
    if b"over 500 records" in page:
        raise Capped
    url = BASE + "resultsreport.cfm?sort=" + urllib.parse.quote("sessiondate asc")
    report = client.get(url).decode("latin-1")
    want = f"{start.strftime('%B %d, %Y')} to {end.strftime('%B %d, %Y')}"
    if want not in report:
        raise RuntimeError(f"export does not match the search {want}")
    n = count_items(report) if "SEARCH RESULTS" in report else 0
    if n >= 500:
        raise Capped
    raw.save(SOURCE, f"{start}_{end}.txt", report.encode("utf-8"), url, items=n, start=str(start), end=str(end))
    return n


def windows(start: dt.date, end: dt.date, days: int) -> list[tuple[dt.date, dt.date]]:
    out, a = [], start
    while a <= end:
        b = min(a + dt.timedelta(days=days - 1), end)
        out.append((a, b))
        a = b + dt.timedelta(days=1)
    return out


def fetch_all(client: Client, start: dt.date = FIRST_MEETING, end: dt.date | None = None,
              days: int = 35, limit: int | None = None, job_name: str = "cvvs-votes", log=print) -> dict:
    end = end or dt.date.today()
    covered = set()  # days already saved, from file names <start>_<end> (split windows included)
    for p in (raw.ROOT / SOURCE).glob("*.txt") if (raw.ROOT / SOURCE).exists() else []:
        a, b = (dt.date.fromisoformat(x) for x in p.stem.split("_"))
        covered.update(a + dt.timedelta(days=i) for i in range((b - a).days + 1))
    # Walk forward over uncovered days. Window length adapts to aim for ~400 items (cap is 500),
    # and a window that still hits the cap is halved and retried.
    days_left = sorted(start + dt.timedelta(days=i) for i in range((end - start).days + 1)
                       if start + dt.timedelta(days=i) not in covered)
    total_days = len(days_left)
    job = jobs.Job(job_name, total_days, note=f"council votes {start} to {end} (progress in days)", test=bool(limit))
    items = splits = done_windows = 0
    span = days
    a = days_left[0] if days_left else None
    while a is not None and (limit is None or done_windows < limit):
        b = min(a + dt.timedelta(days=span - 1), end)
        while any(d in covered for d in (b,)) and b > a:  # don't run into an already-saved range
            b -= dt.timedelta(days=1)
        try:
            n = fetch_window(client, a, b)
        except Capped:
            if a == b:  # a single day over 500 items can't be split further; record and move on
                log(f"  FAILED {a}: over 500 items in one day")
                n = None
                span = 1
                done_windows += 1
                job.tick(1, every=1)
                nxt = [d for d in days_left if d > b and d not in covered]
                a = nxt[0] if nxt else None
                continue
            span = max(1, (b - a).days // 2 + 1)
            splits += 1
            log(f"  {a}..{b} over 500 items; retrying {span} days")
            continue
        except Exception as ex:
            log(f"  FAILED {a}..{b}: {ex}")
            n = None
        length = (b - a).days + 1
        if n is not None:
            items += n
            covered.update(a + dt.timedelta(days=i) for i in range(length))
            span = max(3, min(120, int(length * 400 / max(n, 40))))
        done_windows += 1
        job.tick(length, every=1)
        nxt = [d for d in days_left if d > b and d not in covered]
        a = nxt[0] if nxt else None
    job.finish(items=items, splits=splits, windows=done_windows)
    return {"windows": done_windows, "items": items, "splits": splits}
