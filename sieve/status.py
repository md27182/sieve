"""Regenerate the "Datasets" section of docs/data-map.html from the survey and data/raw.

The page keeps everything outside <!--status:start--> ... <!--status:end--> unchanged.
"""
from __future__ import annotations

import csv
import glob
import html
import json
import time
import tomllib
from collections import Counter
from pathlib import Path

from . import jobs, raw

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "data-map.html"
TRACK = ROOT / "datasets.toml"
LABEL = {"downloaded": "Downloaded", "partial": "Downloading", "paused": "Paused", "tested": "Tested", "stopped": "Stopped",
         "partial-subset": "Subset only", "planned": "Planned", "later": "Later",
         "deferred": "Deferred", "blocked": "Blocked", "": "Not in scope"}


def _survey() -> dict[str, dict]:
    out = {}
    for p in sorted(glob.glob(str(ROOT / "data" / "survey" / "*.csv"))):
        for r in csv.DictReader(open(p, encoding="utf-8")):
            out[r["id"]] = r
    return out


def _downloads() -> dict[str, dict]:
    """id -> latest snapshot info (complete or partial)."""
    out = {}
    base = raw.ROOT / "socrata"
    for d in base.glob("*/*") if base.exists() else []:
        snaps = sorted(p for p in d.iterdir() if p.is_dir())
        if not snaps:
            continue
        done = [s for s in snaps if (s / "COMPLETE.json").exists()]
        running = [s for s in snaps if (s / "RUNNING.json").exists()]
        s = running[-1] if running else done[-1] if done else snaps[-1]
        files = list(s.glob("rows*.json"))
        rec = {"bytes": sum(f.stat().st_size for f in files), "when": s.name[:8]}
        if (s / "RUNNING.json").exists():
            r = json.loads((s / "RUNNING.json").read_text())
            stale = time.time() - r["updated"] > 30 * 60
            rec.update(state="paused" if r.get("paused") else "stopped" if stale else "partial", started=r["started"],
                       est_total_s=r.get("est_total_s"), paused=r.get("paused"), parts_done=r.get("done"), parts=r.get("parts"))
        elif (s / "COMPLETE.json").exists():
            info = json.loads((s / "COMPLETE.json").read_text())
            rec.update(state="partial-subset" if info.get("where") else "downloaded", rows=info.get("rows"))
        elif (s / "TEST.json").exists():
            t = json.loads((s / "TEST.json").read_text())
            rec.update(state="tested", rows=t["rows"], test=t)
        else:
            rec.update(state="stopped")
        if done and rec["state"] != "downloaded" and not json.loads((done[-1] / "COMPLETE.json").read_text()).get("where"):
            prev = json.loads((done[-1] / "COMPLETE.json").read_text())
            rec["previous"] = {"rows": prev.get("rows"), "when": done[-1].name[:8]}
        out[d.name] = rec
    return out


def _n(x) -> str:
    try:
        return f"{int(x):,}"
    except (TypeError, ValueError):
        return ""


def _mb(b: int) -> str:
    return f"{b / 1e9:.2f} GB" if b >= 1e9 else f"{b / 1e6:.1f} MB"


def _clock(ts: float) -> str:
    return time.strftime("%d %b %H:%M", time.localtime(ts))


def _detail(d: dict) -> str:
    if not d:
        return ""
    st = d["state"]
    if st == "partial":
        est = d.get("est_total_s")
        tail = (f", about {est / 60:.0f} min total, done around {_clock(d['started'] + est)}" if est else ", estimating")
        txt = f"started {_clock(d['started'])}{tail}"
    elif st == "paused":
        txt = f"paused with {d.get('parts_done')} of {d.get('parts')} parts saved; {d['paused']}"
    elif st == "stopped":
        txt = f"started {_clock(d['started'])}, stopped without finishing" if d.get("started") else "stopped without finishing"
    elif st == "tested":
        t = d["test"]
        txt = f"test: {t['parts']} of {t['of']} parts, {_n(t['rows'])} rows in {t['seconds']}s; full run about {t['seconds'] * t['of'] / t['parts'] / 60:.0f} min"
    else:
        w = d["when"]
        txt = f"{_n(d.get('rows'))} rows · {_mb(d['bytes'])} · {w[:4]}-{w[4:6]}-{w[6:]}"
    if d.get("previous"):
        p = d["previous"]
        txt += f" (last full copy: {_n(p['rows'])} rows, {p['when'][:4]}-{p['when'][4:6]}-{p['when'][6:]})"
    return f'<br><span class="id">{e_(txt)}</span>'


def e_(s: str) -> str:
    return html.escape(s)


def render() -> str:
    survey, dl = _survey(), _downloads()
    track = tomllib.loads(TRACK.read_text(encoding="utf-8"))
    e = html.escape
    rows_html, groups = [], {}
    for t in track.get("dataset", []):
        s, d = survey.get(t["id"], {}), dl.get(t["id"], {})
        state = d.get("state") or t["status"]
        groups.setdefault(t["group"], []).append(
            f'<tr><td><b>{e(s.get("name", t["id"]))}</b><br><span class="id">{e(t["id"])}</span></td>'
            f'<td>{e(t["note"])}</td><td class="num">{_n(s.get("rows"))}</td>'
            f'<td><span class="pill {state.split("-")[0]}">{LABEL[state]}</span>{_detail(d)}</td></tr>')
    for o in track.get("other", []):
        st, detail = o["status"], ""
        j = jobs.read_all(o["job"]) if o.get("job") else None
        if j:
            if j["state"] == "finished":
                st = "tested" if j.get("test") else "downloaded"
                detail = f"finished {_clock(j['finished'])}: {_n(j['done'])} of {_n(j['total'])} done" + \
                         "".join(f", {k} {_n(v)}" for k, v in j.items() if k in ("fetched", "items", "unavailable"))
            elif time.time() - j["updated"] > 30 * 60:
                st, detail = "stopped", f"started {_clock(j['started'])}, stopped without finishing"
            else:
                st = "partial"
                est = j.get("est_total_s")
                detail = f"started {_clock(j['started'])}" + (
                    f", about {est / 60:.0f} min total, done around {_clock(j['started'] + est)}" if est else ", estimating")
        groups.setdefault(o["group"], []).append(
            f'<tr><td><b>{e(o["name"])}</b></td><td>{e(o["note"])}</td><td class="num"></td>'
            f'<td><span class="pill {st}">{LABEL[st]}</span>' + (f'<br><span class="id">{e(detail)}</span>' if detail else "") + "</td></tr>")
    for g, trs in groups.items():
        rows_html.append(f'<tr class="grp"><td colspan="4">{e(g)}</td></tr>' + "".join(trs))

    full = [r for r in survey.values() if r.get("kind") != "derived view"]
    tracked = {t["id"]: t for t in track.get("dataset", [])}
    total_rows = sum(int(r["rows"]) for r in full if r.get("rows"))
    done = [d for d in dl.values() if d["state"] == "downloaded"]
    for d in done:
        d.setdefault("rows", 0)
    cats = Counter()
    for r in full:
        cats[r.get("category") or "(none)"] += int(r["rows"] or 0)
    inv = sorted(full, key=lambda r: (r.get("category") or "~", -(int(r["rows"] or 0))))
    inv_rows = "".join(
        f'<tr><td>{e(r["name"])}<br><span class="id">{e(r["id"])} · {e(r["domain"])}</span></td>'
        f'<td>{e(r.get("category") or "")}{" (filter)" if r.get("kind") == "filter" else ""}</td>'
        f'<td class="num">{_n(r.get("rows"))}</td>'
        f'<td>{LABEL[(dl.get(r["id"], {}).get("state") or tracked.get(r["id"], {}).get("status", ""))]}</td></tr>'
        for r in inv)
    stamp = time.strftime("%d %b %Y, %H:%M")
    return f"""<!--status:start-->
<section class="band alt" id="datasets"><div class="wrap">
<h2>Datasets and their status</h2>
<p>Updated {stamp}. Generated from the survey and the downloads on disk (<code>python -m sieve status-page</code>).</p>
<div class="figs">
<div><b>{len(full):,}</b><span>datasets on LA's portals ({sum(r.get("kind") == "filter" for r in full)} reachable only as filters)</span></div>
<div><b>{total_rows / 1e9:.2f}B</b><span>rows in all of them, about 90% COVID data</span></div>
<div><b>{len(tracked)}</b><span>datasets tracked for Sieve</span></div>
<div><b>{len(done)}</b><span>downloaded: {sum(d["rows"] or 0 for d in done):,} rows, {_mb(sum(d["bytes"] for d in done))}</span></div>
</div>
<div class="scroll"><table class="stack status">
<thead><tr><th>Dataset</th><th>What it gives</th><th>Rows at source</th><th>Status</th></tr></thead>
<tbody>{"".join(rows_html)}</tbody></table></div>
<details><summary>Full inventory: all {len(full):,} datasets by category</summary>
<div class="scroll"><table class="stack status">
<thead><tr><th>Dataset</th><th>Category</th><th>Rows</th><th>Status</th></tr></thead>
<tbody>{inv_rows}</tbody></table></div></details>
</div></section>
<!--status:end-->"""


CSS = """
<style id="status-css">
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:0;margin:20px 0;border-top:2px solid var(--ink)}
.figs div{padding:14px 16px 14px 0}.figs b{display:block;font-size:clamp(28px,3.4vw,40px);line-height:1.05}
.figs span{font-size:14px;color:var(--mute)}
table.status td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
table.status .id{font-size:13px;color:var(--mute)}
table.status tr.grp td{font-weight:700;padding-top:22px;border-bottom:2px solid var(--ink)}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:13px;font-weight:600;white-space:nowrap;border:1.5px solid currentColor}
.pill.downloaded{color:var(--blue);background:light-dark(#e3eef8,#132536)}
.pill.partial,.pill.paused{color:var(--blue);border-style:dashed}
.pill.tested,.pill.stopped{color:var(--red);border-style:dashed}
.pill.planned{color:var(--ink)}
.pill.later,.pill.deferred{color:var(--mute)}
.pill.blocked{color:var(--red)}
details{margin-top:24px}summary{cursor:pointer;font-weight:600;min-height:44px;display:flex;align-items:center}
</style>"""


def write() -> Path:
    page = PAGE.read_text(encoding="utf-8")
    block = render()
    if "<!--status:start-->" in page:
        a, b = page.index("<!--status:start-->"), page.index("<!--status:end-->") + len("<!--status:end-->")
        page = page[:a] + block + page[b:]
    else:
        page = page.replace('<footer class="band">', block + '\n\n<footer class="band">')
    if 'id="status-css"' not in page:
        page = page.replace("</head>", CSS + "\n</head>")
    PAGE.write_text(page, encoding="utf-8")
    return PAGE
