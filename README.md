# Sieve

Collects public LA City data (budgets, spending, council votes, meeting agendas, 311) into a local raw
archive and a graph database for agents to query. Project background and decisions: `context.md`.

## Setup

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # macOS/Linux: .venv/bin/python
```

## Getting the data (pCloud + rclone)

The raw downloads and the database are too big for git. They live in the shared pCloud folder `sieve`:

```
sieve/raw      every download, unchanged, with a manifest.jsonl (URL, time, sha256) per folder
sieve/survey   row counts of every dataset on LA's open-data portals
sieve/graph    the LatticeDB database file (rebuildable from raw with `python -m sieve build`)
```

1. **Accept the share** in pCloud (email invite, or *Shared* in the pCloud web app). Collaborators have
   view access: you can download, not upload.
2. **Install rclone**: Windows `winget install Rclone.Rclone`, macOS `brew install rclone`,
   Linux see https://rclone.org/install/. Open a new terminal afterwards.
3. **Connect your pCloud account** with `rclone config`:
   `n` (new remote), name **`pcloud`**, storage **`pcloud`**, leave client_id/secret blank,
   advanced config `n`, auto config `y` (log in to pCloud in the browser), then `y` and `q`.
4. **Find the shared folder**: `rclone lsd pcloud:` should list `sieve`. If it shows up under another
   name or path, point Sieve at it, e.g. `SIEVE_REMOTE="pcloud:sieve (1)"`
   (PowerShell: `$env:SIEVE_REMOTE = "pcloud:sieve (1)"`).
5. **Download**:
   ```
   .venv/Scripts/python -m sieve sync-pull            # raw + survey + database into data/
   .venv/Scripts/python -m sieve sync-pull --no-db    # skip the database
   ```
   Re-run it any time to fetch what's new; files you already have are skipped.

Plain rclone works too, e.g. only the vote exports:
`rclone copy "pcloud:sieve/raw/cvvs" data/raw/cvvs`. To check a download against pCloud:
`rclone check pcloud:sieve/raw data/raw --one-way`.

**Uploading** (owner only): `python -m sieve sync` copies `data/raw`, `data/survey` and the database to
pCloud. It only adds files, skips downloads still in progress, and checks checksums afterwards.

The live download status is on the data map page: https://claude.ai/artifact/DxRpq64UjzyiE4QUuX5Edu
