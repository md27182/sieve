"""LatticeDB access. The only module that talks to the database directly.

Every node carries a stable `key` of our own (e.g. "dept:88", "uyzw-yi8n:row-abc"); LatticeDB's
internal ids are never stored anywhere else, so the store can be rebuilt or swapped.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import latticedb as L

DB_DIR = Path(__file__).resolve().parent.parent / "data" / "graph"
DB_PATH = DB_DIR / "sieve.ldb"


def open_db(*, fresh: bool = False, read_only: bool = False) -> L.Database:
    if fresh and DB_DIR.exists():
        shutil.rmtree(DB_DIR)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    db = L.Database(str(DB_PATH), create=not read_only, read_only=read_only)
    db.open()
    return db


def ensure_indexes(db: L.Database, labels: list[str]) -> None:
    for label in labels:
        db.create_node_property_index(label, "key")


class Writer:
    """Get-or-create nodes by key within one write transaction."""

    def __init__(self, tx):
        self.tx = tx
        self.ids: dict[str, int] = {}

    def node(self, label: str, key: str, props: dict) -> int:
        if key not in self.ids:
            n = self.tx.create_node(labels=[label], properties={"key": key, **props})
            self.ids[key] = n.id
        return self.ids[key]

    def edge(self, src_key: str, rel: str, dst_key: str, props: dict | None = None) -> None:
        self.tx.create_edge(self.ids[src_key], self.ids[dst_key], rel, properties=props or None)


def rows(db: L.Database, cypher: str, params: dict | None = None) -> list[dict]:
    res = db.query(cypher, params or {})
    return list(res.rows) if hasattr(res, "rows") else list(res)
