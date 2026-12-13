"""CAO Street and Transportation Projects Oversight Committee (STPOC) agendas -> one row per agenda item.

STPOC is chaired by the City Administrative Officer and meets about quarterly. Each Public Works bureau and
LADOT reports there on project schedules, status, funding and staffing gaps for street and transportation
projects, which is project status after Council approval.

Source: https://cao.lacity.gov/content/capital/stpoc/stpoc.cfm (no robots.txt; plain HTML index, PDF agendas).
Agenda text comes from `pdftotext -layout` (poppler), which must be on PATH.
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
import tempfile
from pathlib import Path

from .http import Client

BASE = "https://cao.lacity.gov/content/capital/stpoc/"
INDEX = BASE + "stpoc.cfm"
FIELDS = ["meeting_date", "meeting_type", "item_number", "item_text", "disposition", "documents", "agenda_url", "meeting_url"]
DISPOSITIONS = ["Discussion and Possible Action by Committee", "Action by Committee", "Note and File"]


def _clean(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _links(html: str, pattern: str) -> list[tuple[str, str]]:
    out = []
    for href, text in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
        if re.search(pattern, href, re.I):
            out.append((_clean(text), href if href.startswith("http") else BASE + href.lstrip("./")))
    return out


def meetings(client: Client) -> list[dict]:
    """Meetings listed on the index page, newest first: date, type, materials page URL."""
    html = client.get(INDEX).decode("utf-8", "replace")
    out = []
    for text, url in _links(html, r"stpoc\d{8}\.cfm$"):
        day = dt.datetime.strptime(re.search(r"stpoc(\d{8})\.cfm", url).group(1), "%Y%m%d").date()
        kind = "Special" if "special" in text.lower() else "Regular" if "regular" in text.lower() else ""
        out.append({"date": day, "type": kind, "url": url})
    return sorted(out, key=lambda m: m["date"], reverse=True)


def _pdf_text(data: bytes) -> str:
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "a.pdf"
        src.write_bytes(data)
        return subprocess.run(["pdftotext", "-layout", str(src), "-"], capture_output=True, check=True, text=True).stdout


def _items(text: str) -> list[tuple[str, str]]:
    """(number, text) for each numbered item between 'AGENDA ITEMS:' and the closing notices."""
    body = text.split("AGENDA ITEMS:", 1)[-1].split("To receive meeting notices", 1)[0]
    items: list[list[str]] = []
    for line in body.splitlines():
        m = re.match(r"\s{0,8}(\d{1,2})\.\s+(.*)", line)
        if m:
            items.append([m.group(1), m.group(2)])
        elif items and line.strip():
            items[-1][1] += " " + line.strip()
    return [(n, re.sub(r"\s+", " ", t).strip()) for n, t in items]


def _item_number(doc_title: str) -> str | None:
    """Leading item number of a document title: '2A. BOE ...' -> '2', '01 STPOC Minutes' -> '1', '00 ... Agenda' -> None."""
    m = re.match(r"\s*0*(\d+)", doc_title)
    return m.group(1) if m and m.group(1) != "0" else None


def agenda_rows(client: Client, meeting: dict) -> list[dict]:
    html = client.get(meeting["url"]).decode("utf-8", "replace")
    docs = _links(html, r"\.pdf$")
    agenda = next((d for d in docs if "agenda" in d[0].lower()), None)
    if agenda is None:
        return []
    rows = []
    for num, text in _items(_pdf_text(client.get(agenda[1]))):
        disp = next((d for d in DISPOSITIONS if re.search(r"[–-]\s*" + d.replace(" ", r"\s+") + r"\.?$", text)), "")
        if disp:
            text = re.sub(r"\s*[–-]\s*" + disp.replace(" ", r"\s+") + r"\.?$", "", text)
        attached = [f"{t} <{u}>" for t, u in docs if u != agenda[1] and _item_number(t) == num]
        rows.append({"meeting_date": meeting["date"].isoformat(), "meeting_type": meeting["type"], "item_number": num,
                     "item_text": text, "disposition": disp, "documents": "\n".join(attached),
                     "agenda_url": agenda[1], "meeting_url": meeting["url"]})
    return rows


def compact(text: str) -> str:
    """Layout text with blank lines dropped and runs of 2+ spaces (table column gaps) turned into ' | '.
    Scanned PDFs come back nearly empty: `chars` near 0 means the document needs OCR."""
    return "\n".join(re.sub(r" {2,}", " | ", line.strip()) for line in text.splitlines() if line.strip())


def _doc_type(title: str) -> str:
    t = title.lower()
    return "agenda" if "agenda" in t else "minutes" if "minutes" in t else "report"


def _pages(pdf: Path) -> int | None:
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    m = re.search(r"^Pages:\s+(\d+)", info, re.M)
    return int(m.group(1)) if m else None


def fetch_documents(client: Client, since: dt.date, log=print) -> list[dict]:
    """Save every PDF (agenda, minutes, reports) for meetings on or after `since` to data/raw/cao/stpoc/<date>/,
    skipping files already on disk. Returns one row per document with its extracted text."""
    from . import raw
    rows = []
    for m in meetings(client):
        if m["date"] < since:
            continue
        source = f"cao/stpoc/{m['date']:%Y%m%d}"
        html = client.get(m["url"]).decode("utf-8", "replace")
        for title, url in _links(html, r"\.pdf$"):
            path = raw.ROOT / source / url.rsplit("/", 1)[1]
            if not path.exists():
                raw.save(source, path.name, client.get(url), url, title=title, meeting_date=m["date"].isoformat())
                log(f"  saved {path.relative_to(raw.ROOT)}")
            text = compact(subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True).stdout)
            rows.append({"meeting_date": m["date"].isoformat(), "meeting_type": m["type"],
                         "item_number": _item_number(title) or "", "doc_type": _doc_type(title), "title": title,
                         "pages": _pages(path), "chars": len(text), "url": url, "text": text})
    return rows


def sample(client: Client, since: dt.date) -> tuple[list[dict], int]:
    """Agenda items for every meeting on or after `since`, plus the number of meetings listed in all."""
    listed = meetings(client)
    rows = [r for m in listed if m["date"] >= since for r in agenda_rows(client, m)]
    return rows, len(listed)
