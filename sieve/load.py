"""Generic loader: latest snapshot of each dataset in sources.toml -> graph nodes and links.

Every column becomes a property, typed from the dataset's own metadata. Nothing per-dataset
lives in code; the only choices are in sources.toml.
"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from . import graph, raw

CONFIG = Path(__file__).resolve().parent.parent / "sources.toml"
SYSTEM = {":id": "_id", ":created_at": "_created_at", ":updated_at": "_updated_at", ":version": "_version"}


def config() -> list[dict]:
    return tomllib.loads(CONFIG.read_text(encoding="utf-8")).get("graph", [])


def _caster(type_name: str):
    if type_name in ("number", "money", "percent", "double"):
        return lambda v: float(v)
    if type_name == "checkbox":
        return lambda v: v in (True, "true", "1", 1)
    if type_name in ("point", "location", "line", "polygon", "multipoint", "multiline", "multipolygon"):
        return lambda v: json.dumps(v)  # keep geometry whole as GeoJSON text
    return lambda v: v if isinstance(v, (str, int, float, bool)) else json.dumps(v)


def _casters(meta: dict) -> dict:
    return {c["fieldName"]: _caster(c.get("dataTypeName", "text")) for c in meta.get("columns", [])}


def load_all(db) -> dict[str, int]:
    counts = {}
    with db.write() as tx:
        w = graph.Writer(tx)
        for g in config():
            snap = raw.latest_snapshot(f"socrata/{g['domain']}/{g['dataset']}")
            if snap is None:
                counts[g["dataset"]] = 0
                continue
            meta = json.loads((snap / "metadata.json").read_bytes())
            cast = _casters(meta)
            n = 0
            for r in (row for p in raw.row_files(snap) for row in json.loads(p.read_bytes())):
                props = {"_dataset": f"{g['domain']}/{g['dataset']}", "_snapshot": snap.name}
                for k, v in r.items():
                    if v is None:
                        continue
                    name = SYSTEM.get(k, k)
                    try:
                        props[name] = cast.get(k, _caster("text"))(v)
                    except (TypeError, ValueError):
                        props[name] = str(v)  # keep the value even if it doesn't parse
                key = f"{g['dataset']}:{r[':id']}"
                w.node(g["label"], key, props)
                for link in g.get("links", []):
                    try:
                        lkey = link["key"].format(**r)
                    except KeyError:  # row lacks a column the link needs
                        continue
                    w.node(link["label"], lkey, {p: r.get(col) for p, col in link.get("props", {}).items()})
                    w.edge(key, link["rel"], lkey)
                n += 1
            counts[g["dataset"]] = n
        tx.commit()
    return counts


def labels() -> list[str]:
    out = []
    for g in config():
        out.append(g["label"])
        out += [l["label"] for l in g.get("links", [])]
    return sorted(set(out))
