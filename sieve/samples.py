"""Micro-dataset: a few hundred random rows from each source we expect to use -> samples/.

Uses the latest local snapshot when there is one; otherwise one small request at a random offset.
"""
from __future__ import annotations

import csv
import datetime as dt
import glob
import json
import random
import re
import urllib.parse
from pathlib import Path

from . import raw, socrata, stpoc
from .http import Client

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples"
N = 300

# (file name, domain, dataset id, note)
SOCRATA = [
    ("budget_vs_actual", "controllerdata.lacity.org", "uyzw-yi8n", "Budget, adjustments and spending by fiscal year, department, fund, account. FY ends in June."),
    ("budget_incremental_changes", "data.lacity.org", "k4k6-bwwv", "Year-to-year changes to the General City Budget."),
    ("district_discretionary_spending", "controllerdata.lacity.org", "ebs9-fdwv", "Council district discretionary expenditures since FY23."),
    ("district_discretionary_balance", "controllerdata.lacity.org", "32qm-7vr3", "Council district discretionary balances since FY23."),
    ("spending_by_month", "controllerdata.lacity.org", "3ctd-sjrm", "City expenditures by month since FY2012."),
    ("revenue", "controllerdata.lacity.org", "hfus-a659", "City revenue."),
    ("appropriations_2010_2025", "data.lacity.org", "5242-pnmt", "Open Budget appropriations, program level, General City Budget only."),
    ("payroll_current", "controllerdata.lacity.org", "g9h8-fvhu", "City employee payroll."),
    ("elected_official_salaries", "controllerdata.lacity.org", "i2m4-kg2v", "Salary rates for elected officials."),
    ("checkbook_payments", "controllerdata.lacity.org", "pggv-e4fn", "Checkbook LA: payments to vendors. Large (6.7M rows)."),
    ("ledger", "controllerdata.lacity.org", "p37u-c75r", "Ledger transactions: appropriations, expenditures, revenues. Large (2.5M rows)."),
    ("council_districts", "data.lacity.org", "pxeu-7j74", "Council district boundaries (2021), polygon as GeoJSON text."),
    ("parks", "data.lacity.org", "4jt3-efvk", "Parks."),
    ("park_facilities", "data.lacity.org", "ax8j-dhzm", "Recreation and Parks facility and park information (2015)."),
    ("census_by_neighborhood_council", "data.lacity.org", "nwj3-ufba", "Census data by neighborhood council."),
    ("311_requests_2024", "data.lacity.org", "b7dx-7gc3", "MyLA311 service requests, 2024 (old format). About 1.4M rows a year."),
    ("311_cases_2026", "data.lacity.org", "2cy6-i7zn", "MyLA311 cases, 2026 (new format since 2025, includes department)."),
]
VOTES_EXPORT = Path(r"C:/Users/Person/.claude/jobs/aa8f1a3a/tmp/cvvs_2026_report.txt")


def _flat(v):
    return v if isinstance(v, (str, int, float, bool)) or v is None else json.dumps(v)


def _write(name: str, rows: list[dict]) -> list[str]:
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols and not k.startswith(":")]
    with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: _flat(r.get(k)) for k in cols})
    return cols


def _survey_rows(dataset: str) -> int | None:
    for p in glob.glob(str(ROOT / "data" / "survey" / "*.csv")):
        for r in csv.DictReader(open(p, encoding="utf-8")):
            if r["id"] == dataset and r["rows"]:
                return int(r["rows"])
    return None


def socrata_sample(client: Client, domain: str, dataset: str, rng: random.Random) -> tuple[list[dict], int, str]:
    snap = raw.latest_snapshot(f"socrata/{domain}/{dataset}")
    if snap is not None:
        meta = json.loads((snap / "manifest.jsonl").read_text().splitlines()[-1])
        if not meta.get("where"):  # a full snapshot, not a subset
            rows = [r for p in raw.row_files(snap) for r in json.loads(raw.read(p))]
            return rng.sample(rows, min(N, len(rows))), len(rows), f"local snapshot {snap.name}"
    total = _survey_rows(dataset) or socrata.count(client, domain, dataset)
    offset = rng.randint(0, max(0, total - N))
    url = f"https://{domain}/resource/{dataset}.json?" + urllib.parse.urlencode({"$limit": N, "$offset": offset})
    return json.loads(client.get(url)), total, f"one request, rows {offset:,}-{offset + N:,}"


def votes_sample(rng: random.Random) -> tuple[list[dict], int]:
    text = VOTES_EXPORT.read_text(encoding="utf-8")
    out = []
    for rec in text.split("SEARCH RESULTS", 1)[1].split("_________________________________________________________"):
        g = lambda k: (re.search(rf"^{re.escape(k)}:\s*(.*)$", rec, re.M) or [None, ""])[1].strip()
        if not g("Council File #"):
            continue
        out.append({"meeting_date": g("Meeting Date"), "item_number": g("Item Number"), "council_file": g("Council File #"),
                    "ayes": g("Ayes Count"), "noes": g("Noes Count"), "absent": g("Absent Count"),
                    "district": g("Pertinent Dist"), "description": rec.split("Description:", 1)[1].strip() if "Description:" in rec else ""})
    return rng.sample(out, min(N, len(out))), len(out)


def build(client: Client) -> Path:
    OUT.mkdir(exist_ok=True)
    rng = random.Random(7)
    lines = ["# Sieve sample data", "",
             f"Up to {N} random rows from each LA public dataset Sieve expects to use, for exploring what the data looks like.",
             "Generated by `python -m sieve samples`. Full datasets are much larger (see \"Full rows\").", "",
             "| File | What it is | Source | Full rows | Columns |", "|---|---|---|---|---|"]
    for name, domain, ds, note in SOCRATA:
        try:
            rows, total, how = socrata_sample(client, domain, ds, rng)
        except Exception as ex:
            lines.append(f"| (failed) {name} | {note} | https://{domain}/d/{ds} | | {type(ex).__name__} |")
            print(f"  {name}: FAILED {ex}")
            continue
        cols = _write(name, rows)
        lines.append(f"| `{name}.csv` ({len(rows)}) | {note} | https://{domain}/d/{ds} | {total:,} | {len(cols)} |")
        print(f"  {name}: {len(rows)} rows, {len(cols)} cols ({how})")
    if VOTES_EXPORT.exists():
        rows, total = votes_sample(rng)
        cols = _write("council_votes_2026", rows)
        lines.append(f"| `council_votes_2026.csv` ({len(rows)}) | Council votes Oct 21 - Dec 9, 2026: council file, tallies, district, item text. "
                     "Totals only; per-member votes come from separate searches. | https://cityclerk.lacity.org/cvvs/search/search.cfm "
                     f"| about 500 per 7 weeks, since 2003 | {len(cols)} |")
        print(f"  council_votes_2026: {len(rows)} rows")
    try:
        since = dt.date.today() - dt.timedelta(days=365)
        rows, listed = stpoc.sample(client, since)
        cols = _write("stpoc_agendas", rows)
        lines.append(f"| `stpoc_agendas.csv` ({len(rows)}) | CAO Street and Transportation Projects Oversight Committee: one row per agenda item, "
                     f"meetings since {since.isoformat()}. Status, funding and staffing of street projects after approval; report PDFs linked per item. "
                     f"| {stpoc.INDEX} | {listed} meetings listed, since 2023 | {len(cols)} |")
        print(f"  stpoc_agendas: {len(rows)} rows")
        docs = stpoc.fetch_documents(client, since, log=lambda *a: None)
        cols = _write("stpoc_documents", docs)
        lines.append(f"| `stpoc_documents.csv` ({len(docs)}) | The same STPOC meetings: every agenda, minutes and report PDF, one row per document, "
                     "with extracted text (table columns separated by ' | '). Reports list each department's projects with scope, cost, funding, "
                     f"percent complete and status. Low `chars` = scanned, needs OCR. PDFs kept in data/raw/cao/stpoc/. | {stpoc.INDEX} | | {len(cols)} |")
        print(f"  stpoc_documents: {len(docs)} rows")
    except Exception as ex:
        lines.append(f"| (failed) stpoc_agendas | STPOC agenda items | {stpoc.INDEX} | | {type(ex).__name__} |")
        print(f"  stpoc_agendas: FAILED {ex}")
    lines += ["", "Not included: council files themselves (lms.lacity.gov blocks automated access), meeting agendas "
              "(PrimeGov's robots.txt disallows crawling), and campaign/lobbying data (deferred)."]
    (OUT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return OUT
