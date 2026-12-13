"""Raw archive: every fetched payload is kept on disk, unchanged. The database is rebuilt from here."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data" / "raw"


def save(source: str, name: str, payload: bytes, url: str, **meta) -> Path:
    d = ROOT / source
    d.mkdir(parents=True, exist_ok=True)
    path = d / name
    path.write_bytes(payload)
    entry = {"file": name, "url": url, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), **meta}
    with (d / "manifest.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return path


def mark_complete(source: str, **info) -> None:
    (ROOT / source / "COMPLETE.json").write_text(json.dumps(info), encoding="utf-8")


def latest_snapshot(source: str) -> Path | None:
    """Newest finished snapshot folder under data/raw/<source> (partial test runs are skipped)."""
    d = ROOT / source
    snaps = sorted(p for p in d.iterdir() if (p / "COMPLETE.json").exists()) if d.exists() else []
    return snaps[-1] if snaps else None


def row_files(snap: Path) -> list[Path]:
    return sorted(snap.glob("rows*.json"))
