"""Agent-facing tools. Plain inputs, short readable answers, a source on every fact,
and a hint about what to call next. Written for weak models as much as strong ones."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from . import graph


def _fy_now() -> int:
    t = dt.date.today()
    return t.year + 1 if t.month >= 7 else t.year


def _money(x: float) -> str:
    a = abs(x)
    s = f"${a/1e9:.2f}B" if a >= 1e9 else f"${a/1e6:.1f}M" if a >= 1e6 else f"${a/1e3:.0f}K" if a >= 1e3 else f"${a:.0f}"
    return "-" + s if x < 0 else s


def _pct(new: float, old: float) -> str:
    return "n/a" if not old else f"{(new - old) / old * 100:+.0f}%"


def _find_departments(db, name: str) -> list[dict]:
    depts = graph.rows(db, "MATCH (d:Department) RETURN d.key AS key, d.code AS code, d.name AS name")
    words = [w for w in name.upper().replace("&", "AND").split() if w not in ("DEPARTMENT", "DEPT", "OF", "THE")]
    return [d for d in depts if words and all(w.rstrip("S") in d["name"] for w in words)]


def budget_history(department: str, years: int = 6) -> str:
    """Budget vs actual spending by fiscal year for a city department, e.g. "parks" or "recreation and parks"."""
    db = graph.open_db(read_only=True)
    try:
        matches = _find_departments(db, department)
        if not matches:
            names = sorted(d["name"] for d in graph.rows(db, "MATCH (d:Department) RETURN d.name AS name"))
            return f'No department matches "{department}". Known departments: {"; ".join(names)}.'
        out = []
        for d in matches:
            lines = graph.rows(db, (
                "MATCH (b:BudgetLine)-[:FOR_DEPARTMENT]->(d:Department {key: $k}) "
                "RETURN b.budget_fiscal_year AS fy, b.account_name AS account, b.adopted_budget_amount AS adopted, "
                "b.total_budget AS budget, b.actual_expense AS spent, b._dataset AS dataset"), {"k": d["key"]})
            by_fy = defaultdict(lambda: [0.0, 0.0, 0.0])
            by_acct = defaultdict(lambda: defaultdict(float))
            for r in lines:
                fy = int(float(r["fy"]))
                t = by_fy[fy]
                t[0] += r["adopted"] or 0; t[1] += r["budget"] or 0; t[2] += r["spent"] or 0
                by_acct[r["account"]][fy] += r["spent"] or 0
            fys = sorted(by_fy)[-years:]
            cur = _fy_now()
            out.append(f"{d['name'].title()} (department {d['code']}), budget vs actual by fiscal year "
                       f"(FY ends in June; FY{cur} is in progress):")
            prev = None
            for fy in fys:
                a, b, s = by_fy[fy]
                note = " (in progress)" if fy >= cur else ""
                chg = f", adopted {_pct(a, by_fy[prev][0])} vs FY{prev}" if prev and a and by_fy[prev][0] else ""
                out.append(f"- FY{fy}{note}: adopted {_money(a)}, final budget {_money(b)}, spent {_money(s)}{chg}")
                prev = fy
            done = [fy for fy in fys if fy < cur]
            if len(done) >= 2:
                y0, y1 = done[-2], done[-1]
                moves = sorted(((by_acct[k][y1] - by_acct[k][y0], k) for k in by_acct), key=lambda m: m[0])
                cuts = [f"{k.title()} {_money(v)}" for v, k in moves[:3] if v < 0]
                rises = [f"{k.title()} +{_money(v)}" for v, k in moves[::-1][:3] if v > 0]
                out.append(f"  Biggest spending changes FY{y0} to FY{y1}: "
                           f"down: {', '.join(cuts) or 'none'}; up: {', '.join(rises) or 'none'}. "
                           "A drop can be money moved between accounts or funds, not necessarily a cut.")
            if lines:
                dom, ds = lines[0]["dataset"].split("/")
                out.append(f"  Source: https://{dom}/d/{ds}")
        return "\n".join(out)
    finally:
        db.close()
