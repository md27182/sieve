"""Socrata (SODA) portals: catalog, row counts, and lossless dataset snapshots.

A snapshot is data/raw/socrata/<domain>/<dataset>/<UTC timestamp>/ holding
  metadata.json   the dataset's own description (columns, types, update times)
  rows.json       every row, including system fields :id, :created_at, :updated_at
and an entry in that dataset's manifest.jsonl.
"""
from __future__ import annotations

import json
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
        raise TooLarge(f"{domain}/{dataset} has {n:,} rows; needs a bulk method")
    params = {"$select": ":*, *", "$limit": n + 1000}
    if where:
        params["$where"] = where
    url = f"https://{domain}/resource/{dataset}.json?" + urllib.parse.urlencode(params)
    body = client.get(url)
    got = len(json.loads(body))
    raw.save(source, "rows.json", body, url, rows=got, expected_rows=n, where=where)
    if got != n:
        raise RuntimeError(f"{domain}/{dataset}: expected {n} rows, got {got}")
    return {"source": source, "rows": got}
