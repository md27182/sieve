"""Progress records for long downloads, read by the status page: data/jobs/<name>.json."""
from __future__ import annotations

import json
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "data" / "jobs"


class Job:
    def __init__(self, name: str, total: int, note: str = "", test: bool = False):
        DIR.mkdir(parents=True, exist_ok=True)
        self.path = DIR / f"{name}.json"
        self.total, self.done, self.note, self.test = total, 0, note, test
        self.started = time.time()
        self._t_first = None
        self._write(state="running")

    def _write(self, **extra):
        elapsed = time.time() - self.started
        est = elapsed / self.done * self.total if self.done else None
        self.path.write_text(json.dumps({"started": self.started, "updated": time.time(), "done": self.done,
                                         "total": self.total, "est_total_s": est, "note": self.note,
                                         "test": self.test, **extra}),
                             encoding="utf-8")

    def tick(self, n: int = 1, every: int = 10):
        self.done += n
        if self.done % every == 0 or self.done == self.total:
            self._write(state="running")

    def finish(self, **summary):
        self._write(state="finished", finished=time.time(), **summary)


def read(name: str) -> dict | None:
    p = DIR / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def read_all(pattern: str) -> dict | None:
    """One job, or several parallel workers (pattern ending in *) combined into one record."""
    if not pattern.endswith("*"):
        return read(pattern)
    parts = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(DIR.glob(pattern + ".json"))]
    if not parts:
        return None
    started = min(p["started"] for p in parts)
    ends = [p["started"] + p["est_total_s"] for p in parts if p.get("est_total_s")]
    out = {"started": started, "updated": max(p["updated"] for p in parts),
           "done": sum(p["done"] for p in parts), "total": sum(p["total"] for p in parts),
           "est_total_s": (max(ends) - started) if len(ends) == len(parts) else None,
           "test": any(p.get("test") for p in parts),
           "state": "finished" if all(p["state"] == "finished" for p in parts) else "running"}
    if out["state"] == "finished":
        out["finished"] = max(p["finished"] for p in parts)
        out["items"] = sum(p.get("items", 0) for p in parts)
    return out
