"""PrimeGov (lacity.primegov.com): LA's meeting portal until the move to lms.lacity.gov (Oct 2026).

robots.txt disallows all; used by explicit project decision (see http.ROBOTS_OVERRIDE).
Raw layout under data/raw/primegov/:
  meetings/<year>.json                       meeting lists (with each meeting's document list)
  agendas/<year>/<meetingId>-<templateId>.html   HTML agendas
  attachments/<key>.<ext>                    documents attached to agenda items (key: h-/a-/d- + id)
Downloads skip files already on disk, so every step can be stopped and resumed.
"""
from __future__ import annotations

import json
import re
import sys

from . import jobs, raw
from .http import Client

BASE = "https://lacity.primegov.com"
HTML_AGENDAS = {"HTML Agenda", "HTML Special Agenda", "HTML Revised Agenda", "HTML Supplemental Agenda"}
# Agenda item documents, in the link formats PrimeGov has used (newer agendas use the first).
ATTACH_FORMS = [
    ("h", re.compile(r"/api/compilemeetingattachmenthistory/historyattachment/\?historyId=([0-9a-f-]{36})"),
     "/api/compilemeetingattachmenthistory/historyattachment/?historyId={}"),
    ("a", re.compile(r"/meeting/attachment/(\d+)\.pdf"), "/meeting/attachment/{}.pdf"),
    ("d", re.compile(r"/meeting/document/(\d+)\.pdf"), "/meeting/document/{}.pdf"),
]


def attachments_in(html: str) -> list[tuple[str, str]]:
    """[(key, path)] for every agenda-item document linked in an agenda, in order, unique."""
    out = {}
    for prefix, rx, path in ATTACH_FORMS:
        for m in rx.finditer(html):
            out.setdefault(f"{prefix}-{m.group(1)}", (m.start(), path.format(m.group(1))))
    return [(k, p) for k, (_, p) in sorted(out.items(), key=lambda kv: kv[1][0])]


def meeting_lists(client: Client, years: range) -> dict[int, int]:
    out = {}
    for y in years:
        url = f"{BASE}/api/v2/PublicPortal/ListArchivedMeetings?year={y}"
        body = client.get(url)
        out[y] = len(json.loads(body))
        raw.save("primegov/meetings", f"{y}.json", body, url, meetings=out[y])
    return out


def meetings(years: range | None = None) -> list[dict]:
    out = []
    for p in sorted((raw.ROOT / "primegov" / "meetings").glob("*.json")):
        if p.stem.isdigit() and (years is None or int(p.stem) in years):
            out += json.loads(p.read_bytes())
    return out


def agenda_targets(years: range) -> list[tuple[dict, dict]]:
    return [(m, d) for m in meetings(years) for d in m["documentList"]
            if d["templateName"] in HTML_AGENDAS and d["compileOutputType"] == 3]


def _agenda_path(m: dict, d: dict):
    return raw.ROOT / "primegov" / "agendas" / m["dateTime"][:4] / f"{m['id']}-{d['templateId']}.html"


GONE = b"no longer available"
UNAVAILABLE = raw.ROOT / "primegov" / "agendas" / "unavailable.jsonl"


def _unavailable() -> set[int]:
    return {json.loads(l)["template_id"] for l in UNAVAILABLE.read_text().splitlines()} if UNAVAILABLE.exists() else set()


def fetch_agendas(client: Client, years: range, limit: int | None = None, log=print) -> dict:
    gone = _unavailable()
    todo = [(m, d) for m, d in agenda_targets(years)
            if not _agenda_path(m, d).exists() and d["templateId"] not in gone][:limit]
    job = jobs.Job("primegov-agendas", len(todo), note=f"HTML agendas {years.start}-{years.stop - 1}", test=bool(limit))
    got = 0
    for m, d in todo:
        url = f"{BASE}/Portal/Meeting?meetingTemplateId={d['templateId']}"
        try:
            body = client.get(url)
        except Exception as ex:  # one bad meeting shouldn't stop the run; it is retried next run
            log(f"  FAILED {m['id']} {m['title']} {m['dateTime'][:10]}: {ex}")
            job.tick()
            continue
        if GONE in body[:5000] and len(body) < 5000:  # PrimeGov's "document no longer available" page
            UNAVAILABLE.parent.mkdir(parents=True, exist_ok=True)
            with UNAVAILABLE.open("a") as f:
                f.write(json.dumps({"template_id": d["templateId"], "meeting_id": m["id"], "date": m["dateTime"]}) + "\n")
            job.tick()
            continue
        p = _agenda_path(m, d)
        raw.save(str(p.parent.relative_to(raw.ROOT)), p.name, body, url, meeting_id=m["id"],
                 title=m.get("title"), date=m["dateTime"], template=d["templateName"],
                 attachments=len(attachments_in(body.decode("utf-8", "replace"))))
        got += 1
        job.tick()
    job.finish(fetched=got, unavailable=len(_unavailable()) - len(gone))
    return {"fetched": got, "planned": len(todo), "unavailable": len(_unavailable()) - len(gone)}


def attachment_targets(years: range, title_prefix: str | None = None) -> list[tuple[str, str]]:
    out = {}
    for m, d in agenda_targets(years):
        if title_prefix and not (m.get("title") or "").startswith(title_prefix):
            continue
        p = _agenda_path(m, d)
        if p.exists():
            for k, path in attachments_in(p.read_text(encoding="utf-8", errors="replace")):
                out.setdefault(k, path)
    return list(out.items())


def _ext(body: bytes) -> str:
    return "pdf" if body[:4] == b"%PDF" else "zip" if body[:2] == b"PK" else "bin"


def fetch_attachments(client: Client, years: range, title_prefix: str | None = None,
                      limit: int | None = None, log=print) -> dict:
    d = raw.ROOT / "primegov" / "attachments"
    have = {p.stem for p in d.glob("*.*")} if d.exists() else set()
    todo = [(k, p) for k, p in attachment_targets(years, title_prefix) if k not in have][:limit]
    job = jobs.Job("primegov-attachments", len(todo),
                   note=f"agenda attachments {years.start}-{years.stop - 1}" + (f", {title_prefix}" if title_prefix else ""),
                   test=bool(limit))
    got = size = 0
    for key, path in todo:
        url = BASE + path
        try:
            body = client.get(url)
        except Exception as ex:
            log(f"  FAILED {key}: {ex}")
            job.tick()
            continue
        raw.save("primegov/attachments", f"{key}.{_ext(body)}", body, url)
        got += 1
        size += len(body)
        job.tick()
    job.finish(fetched=got, bytes=size)
    return {"fetched": got, "planned": len(todo), "bytes": size}
