"""Socrata (SODA) portals: catalog, row counts, and lossless dataset snapshots.

A snapshot is data/raw/socrata/<domain>/<dataset>/<UTC timestamp>/ holding
  metadata.json   the dataset's own description (columns, types, update times)
  rows.json       every row, including system fields :id, :created_at, :updated_at
and an entry in that dataset's manifest.jsonl.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse

from . import raw
from .http import Client

CATALOG = "https://api.us.socrata.com/api/catalog/v1"
SINGLE_REQUEST_MAX = 1_000_000  # rows; above this a different method is needed (decided per dataset)


class TooLarge(Exception):
    pass


def catalog(client: Client, domain: str, only: str = "dataset") -> list[dict]:
    """Every entry of one type ("dataset", "filter", ...) the portal lists in the public catalog."""
    out, offset = [], 0
    while True:
        url = CATALOG + "?" + urllib.parse.urlencode({"domains": domain, "only": only, "limit": 100, "offset": offset})
        page = json.loads(client.get(url))
        out += page["results"]
        offset += 100
        if offset >= page.get("resultSetSize", 0) or not page["results"]:
            return out


def count(client: Client, domain: str, dataset: str, where: str | None = None) -> int:
    params = {"$select": "count(*) AS n"}
    if where:
        params["$where"] = where
    body = client.get(f"https://{domain}/resource/{dataset}.json?" + urllib.parse.urlencode(params))
    return int(json.loads(body)[0]["n"])


def snapshot(client: Client, domain: str, dataset: str, where: str | None = None) -> dict:
    """Save metadata and all rows (optionally a `where` subset) as a new snapshot."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    source = f"socrata/{domain}/{dataset}/{stamp}"
    meta_url = f"https://{domain}/api/views/{dataset}.json"
    raw.save(source, "metadata.json", client.get(meta_url), meta_url)

    n = count(client, domain, dataset, where)
    if n > SINGLE_REQUEST_MAX:
        raise TooLarge(f"{domain}/{dataset} has {n:,} rows; use partition_by=<date column>")
    got = _fetch_part(client, domain, dataset, source, "rows.json", where, n)
    raw.mark_complete(source, rows=got, where=where)
    return {"source": source, "rows": got}


def _and(*clauses: str | None) -> str | None:
    parts = [f"({c})" for c in clauses if c]
    return " AND ".join(parts) or None


def _fetch_part(client: Client, domain: str, dataset: str, source: str, name: str, where: str | None, n: int) -> int:
    params = {"$select": ":*, *", "$limit": n + 1000}
    if where:
        params["$where"] = where
    url = f"https://{domain}/resource/{dataset}.json?" + urllib.parse.urlencode(params)
    body = client.get(url)
    got = len(json.loads(body))
    raw.save(source, name, body, url, rows=got, expected_rows=n, where=where)
    if got != n:
        raise RuntimeError(f"{domain}/{dataset} {name}: expected {n} rows, got {got}")
    return got


def _months(start: str, end: str) -> list[tuple[str, str]]:
    """[(first day, first day of next month), ...] covering start..end (ISO dates)."""
    y, m = int(start[:4]), int(start[5:7])
    out = []
    while (y, m) <= (int(end[:4]), int(end[5:7])):
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        out.append((f"{y:04d}-{m:02d}-01T00:00:00", f"{ny:04d}-{nm:02d}-01T00:00:00"))
        y, m = ny, nm
    return out


def snapshot_by_month(client: Client, domain: str, dataset: str, column: str,
                      where: str | None = None, max_parts: int | None = None, log=print, by: str = "month") -> dict:
    """Large datasets: one request per calendar month of `column` (by="month"), or per distinct value
    of `column` (by="value", for datasets without a date), plus one for rows where it is null.
    Each part's row count is checked against the server, and the parts must add up to the total.
    A stopped full run (RUNNING.json left behind) is resumed: parts already saved with the right
    row count are kept, the rest are fetched into the same snapshot folder."""
    base = raw.ROOT / "socrata" / domain / dataset
    stopped = sorted(p for p in base.iterdir() if (p / "RUNNING.json").exists()) if base.exists() and not max_parts else []
    kept: dict[str, int] = {}
    if stopped:
        source = f"socrata/{domain}/{dataset}/{stopped[-1].name}"
        for line in (stopped[-1] / "manifest.jsonl").read_text().splitlines():
            e = json.loads(line)
            if e["file"].startswith("rows") and e.get("rows") == e.get("expected_rows"):
                kept[e["file"]] = e["rows"]
        log(f"  resuming {stopped[-1].name}: {len(kept)} parts already saved")
    else:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        source = f"socrata/{domain}/{dataset}/{stamp}"
        meta_url = f"https://{domain}/api/views/{dataset}.json"
        raw.save(source, "metadata.json", client.get(meta_url), meta_url)
    total = count(client, domain, dataset, where)
    if by == "value":
        q = {"$select": f"{column} AS v", "$group": column, "$order": column, "$limit": 50000}
        if where:
            q["$where"] = where
        vals = [r["v"] for r in json.loads(client.get(f"https://{domain}/resource/{dataset}.json?"
                                                       + urllib.parse.urlencode(q))) if "v" in r]
        lit = lambda v: v if re.fullmatch(r"-?\d+(\.\d+)?", v) else "'" + v.replace("'", "''") + "'"
        parts = [(f"rows-{re.sub(r'[^A-Za-z0-9._-]', '_', v)}.json", f"{column} = {lit(v)}") for v in vals]
    else:
        q = {"$select": f"min({column}) AS lo, max({column}) AS hi"}
        if where:
            q["$where"] = where
        span = json.loads(client.get(f"https://{domain}/resource/{dataset}.json?" + urllib.parse.urlencode(q)))[0]
        parts = [(f"rows-{a[:7]}.json", f"{column} >= '{a}' AND {column} < '{b}'") for a, b in _months(span["lo"], span["hi"])]
    parts.append(("rows-null.json", f"{column} IS NULL"))
    got = 0
    todo = parts[:max_parts] if max_parts else parts
    started = time.time()
    progress = raw.ROOT / source / "RUNNING.json"

    def note(**extra):
        progress.write_text(json.dumps({"started": started, "updated": time.time(), "parts": len(todo),
                                        "test": bool(max_parts), **extra}), encoding="utf-8")
    note(done=0, est_total_s=None)
    for i, (name, clause) in enumerate(todo, 1):
        if name in kept and (raw.ROOT / source / name).exists():
            got += kept[name]
            continue
        w = _and(where, clause)
        t = time.time()
        n = count(client, domain, dataset, w)
        got += _fetch_part(client, domain, dataset, source, name, w, n) if n else 0
        elapsed = time.time() - started
        fresh_rows = got - sum(kept.values())  # estimate by rows, since parts vary hugely in size
        note(done=i, est_total_s=elapsed + elapsed / fresh_rows * max(0, total - got) if fresh_rows > 1000 else None)
        log(f"  {name}: {n:,} rows in {time.time() - t:.0f}s ({got:,}/{total:,} so far)")
    progress.unlink()
    complete = max_parts is None or max_parts >= len(parts)
    if not complete:
        (raw.ROOT / source / "TEST.json").write_text(json.dumps({"parts": len(todo), "of": len(parts), "rows": got,
                                                                  "seconds": round(time.time() - started)}))
    live = None
    if complete and got != total:
        # A live dataset can grow while we download. Each part was checked against the server when
        # fetched; accept the snapshot if the total now falls between the start and end counts.
        end_total = count(client, domain, dataset, where)
        if not (min(total, end_total) <= got <= max(total, end_total)):
            raise RuntimeError(f"{domain}/{dataset}: parts add to {got:,}; dataset had {total:,} at start, "
                               f"{end_total:,} at end")
        live = {"rows_at_start": total, "rows_at_end": end_total}
        log(f"  live dataset: {total:,} rows at start, {end_total:,} at end, saved {got:,}")
    if complete:
        raw.mark_complete(source, rows=got, where=where, partition_by=column, **({"live": live} if live else {}))
    return {"source": source, "rows": got, "total": total, "complete": complete}
