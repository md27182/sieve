"""Raw archive: every fetched payload is kept on disk, unchanged. The database is rebuilt from here."""
from __future__ import annotations

import hashlib
import json
import time
import gzip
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
    """Row files of a snapshot, compressed (.json.gz) or not."""
    return sorted(snap.glob("rows*.json")) + sorted(snap.glob("rows*.json.gz"))


def read(p: Path) -> bytes:
    """A raw file's original bytes, whether or not it has been compressed."""
    return gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()


def compress(snap: Path, log=print) -> tuple[int, int]:
    """Gzip a finished snapshot's row files in place. Each .gz is checked to decompress to the exact
    bytes recorded in manifest.jsonl (sha256) before the original is deleted. Returns (before, after) bytes."""
    if not (snap / "COMPLETE.json").exists():
        raise RuntimeError(f"{snap}: not complete; compress only finished snapshots")
    sums = {}
    for line in (snap / "manifest.jsonl").read_text().splitlines():
        e = json.loads(line)
        sums[e["file"]] = e["sha256"]
    before = after = 0
    for p in sorted(snap.glob("rows*.json")):
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() != sums.get(p.name):
            raise RuntimeError(f"{p}: does not match its manifest checksum; left as is")
        gz = p.with_name(p.name + ".gz")
        tmp = gz.with_name(gz.name + ".tmp")
        tmp.write_bytes(gzip.compress(data, compresslevel=6, mtime=0))
        if hashlib.sha256(gzip.decompress(tmp.read_bytes())).hexdigest() != sums[p.name]:
            tmp.unlink()
            raise RuntimeError(f"{p}: compressed copy did not round-trip; left as is")
        tmp.replace(gz)
        p.unlink()
        before += len(data)
        after += gz.stat().st_size
    if before:
        log(f"  {snap.relative_to(ROOT)}: {before / 1e6:,.0f} MB -> {after / 1e6:,.0f} MB")
    return before, after
