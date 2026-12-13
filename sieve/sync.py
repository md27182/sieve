"""Copy the raw archive and the graph database to cloud storage with rclone (default remote: pcloud:sieve).

- data/raw and data/survey are copied, never synced: files are only added or updated, nothing on the
  remote is deleted. Snapshot folders still being downloaded (RUNNING.json present) are skipped.
- The database is copied from a consistent point: it is opened and closed first (flushing the
  write-ahead log), and the copy is refused while any LatticeDB writer could be running.
- Afterwards `rclone check` compares sizes and checksums of what was copied.

Setup (once per machine): install rclone and run `rclone config` to add a remote named "pcloud".
Override the target with SIEVE_REMOTE (e.g. "pcloud:sieve") and the binary with RCLONE.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data"
REMOTE = os.environ.get("SIEVE_REMOTE", "pcloud:sieve")


def rclone() -> str:
    found = os.environ.get("RCLONE") or shutil.which("rclone")
    if not found:  # winget installs outside PATH until a new terminal is opened
        pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        hits = sorted(pkgs.glob("Rclone.Rclone_*/rclone-*/rclone.exe")) if pkgs.exists() else []
        found = str(hits[-1]) if hits else None
    if not found:
        raise SystemExit("rclone not found: install it (winget install Rclone.Rclone) or set RCLONE")
    return found


def _run(*args: str) -> int:
    print("$ rclone", " ".join(args))
    return subprocess.call([rclone(), *args])


def push(db: bool = True, dry_run: bool = False, exclude: list[str] | None = None) -> int:
    skip = ["--exclude-if-present", "RUNNING.json"] + [x for pat in exclude or [] for x in ("--exclude", pat)]
    common = skip + ["--transfers", "4", "--stats", "30s", "--stats-one-line"]
    if dry_run:
        common.append("--dry-run")
    rc = 0
    for sub in ("raw", "survey"):
        if (ROOT / sub).exists():
            rc |= _run("copy", str(ROOT / sub), f"{REMOTE}/{sub}", *common)
            if not dry_run:
                rc |= _run("check", str(ROOT / sub), f"{REMOTE}/{sub}", "--one-way", *skip)
    if db:
        rc |= push_db(dry_run)
    return rc


def push_db(dry_run: bool = False) -> int:
    from . import graph
    if not graph.DB_PATH.exists():
        print("no database to copy")
        return 0
    graph.open_db(read_only=False).close()  # flush the write-ahead log into the main file
    with tempfile.TemporaryDirectory() as tmp:  # upload a frozen copy, not the live file
        for p in graph.DB_DIR.iterdir():
            shutil.copy2(p, tmp)
        args = ["copy", tmp, f"{REMOTE}/graph", "--stats-one-line"] + (["--dry-run"] if dry_run else [])
        rc = _run(*args)
        if not dry_run:
            rc |= _run("check", tmp, f"{REMOTE}/graph", "--one-way")
    return rc


def pull(dest: Path = ROOT, db: bool = True) -> int:
    """For collaborators: fetch the archive (and database) from the remote into data/."""
    rc = 0
    for sub in ("raw", "survey") + (("graph",) if db else ()):
        rc |= _run("copy", f"{REMOTE}/{sub}", str(dest / sub), "--transfers", "4", "--stats-one-line")
    return rc
