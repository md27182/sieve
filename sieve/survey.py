"""Size survey: list every dataset on the LA Socrata portals with its row and column counts.

Writes data/survey/<date>.csv and saves the raw catalog pages to data/raw/survey/.
Derived views (filtered copies of another dataset) are listed but not counted.
"""
from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

from . import raw, socrata
from .http import Client

DOMAINS = ["data.lacity.org", "controllerdata.lacity.org"]  # LA's Socrata portals
OUT = Path(__file__).resolve().parent.parent / "data" / "survey"
FIELDS = ["domain", "id", "name", "category", "kind", "parent", "rows", "columns", "data_updated", "count_seconds", "error"]


def run_filters(client: Client, domains: list[str] = DOMAINS) -> Path:
    """Second pass: filtered views whose parent is not a public catalog dataset (e.g. 311 by year).
    Their parent can't be mirrored, so the filter itself is the only public copy."""
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{time.strftime('%Y-%m-%d')}-filters.csv"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    public = {res["resource"]["id"] for dom in domains for res in socrata.catalog(client, dom)}
    todo = []
    for dom in domains:
        cat = socrata.catalog(client, dom, only="filter")
        raw.save(f"survey/{stamp}", f"catalog-filters-{dom}.json", json.dumps(cat).encode(), socrata.CATALOG, domain=dom, filters=len(cat))
        todo += [(dom, e) for e in cat if not set(e["resource"].get("parent_fxf") or []) & public]
    print(f"{len(todo)} filtered views with non-public parents; counting", file=sys.stderr, flush=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for i, (dom, e) in enumerate(todo, 1):
            res = e["resource"]
            row = {"domain": dom, "id": res["id"], "name": res["name"],
                   "category": (e.get("classification", {}).get("domain_category") or ""), "kind": "filter",
                   "parent": ",".join(res.get("parent_fxf") or []), "columns": len(res.get("columns_field_name") or []),
                   "data_updated": (res.get("data_updated_at") or "")[:10], "rows": "", "count_seconds": "", "error": ""}
            t = time.time()
            try:
                row["rows"] = socrata.count(client, dom, res["id"])
            except Exception as ex:
                row["error"] = f"{type(ex).__name__}: {ex}"[:200]
            row["count_seconds"] = round(time.time() - t, 1)
            w.writerow(row)
            f.flush()
            print(f"  {i}/{len(todo)}", file=sys.stderr, flush=True)
    return path


def run(client: Client, domains: list[str] = DOMAINS) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{time.strftime('%Y-%m-%d')}.csv"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    entries = []
    for dom in domains:
        cat = socrata.catalog(client, dom)
        raw.save(f"survey/{stamp}", f"catalog-{dom}.json", json.dumps(cat).encode(), socrata.CATALOG, domain=dom, datasets=len(cat))
        entries += [(dom, e) for e in cat]
    print(f"{len(entries)} catalog entries; counting rows (progress below)", file=sys.stderr, flush=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for i, (dom, e) in enumerate(entries, 1):
            res = e["resource"]
            parent = ",".join(res.get("parent_fxf") or [])
            row = {"domain": dom, "id": res["id"], "name": res["name"],
                   "category": (e.get("classification", {}).get("domain_category") or ""),
                   "kind": "derived view" if parent else res.get("type", ""), "parent": parent,
                   "columns": len(res.get("columns_field_name") or []),
                   "data_updated": (res.get("data_updated_at") or "")[:10], "rows": "", "count_seconds": "", "error": ""}
            if not parent:
                t = time.time()
                try:
                    row["rows"] = socrata.count(client, dom, res["id"])
                except Exception as ex:  # record and move on; one bad dataset shouldn't stop the survey
                    row["error"] = f"{type(ex).__name__}: {ex}"[:200]
                row["count_seconds"] = round(time.time() - t, 1)
            w.writerow(row)
            f.flush()
            if i % 25 == 0:
                print(f"  {i}/{len(entries)}", file=sys.stderr, flush=True)
    return path
