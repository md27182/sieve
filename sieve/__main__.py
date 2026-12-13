"""python -m sieve <command>

  survey                          list every dataset on the LA portals with row counts -> data/survey/
  survey-filters                  count filtered views whose parent isn't public (e.g. 311 by year)
  snapshot DOMAIN DATASET [WHERE] save a dataset (or a SoQL WHERE subset) losslessly to data/raw
  snapshot-by-month DOMAIN DATASET DATE_COLUMN [MAX_PARTS]
                                  same, for large datasets: one request per month (MAX_PARTS = test run)
  samples                         a few hundred random rows per expected dataset -> samples/
  stpoc-sample [SINCE]            CAO street-project oversight agendas, minutes and reports since SINCE (default a year ago)
                                  -> data/raw/cao/stpoc/, samples/stpoc_agendas.csv, samples/stpoc_documents.csv
  snapshot-by-value DOMAIN DATASET COLUMN [MAX_PARTS]   same, one part per distinct value (no date column)
  compress DATASET...             gzip row files of the named datasets' finished snapshots (checksum-verified)
  primegov-meetings FROM TO        save PrimeGov meeting lists for years FROM..TO
  primegov-agendas FROM TO [LIMIT] save HTML agendas (skips ones on disk)
  primegov-attachments FROM TO [TITLE_PREFIX] [LIMIT]
                                  save agenda-item documents, e.g. 2024 2026 "City Council Meeting" 100
  votes [FROM TO [NAME]] [LIMIT]  save council vote exports (default 2003-07-01 to today), adaptive windows
  sync [--no-db] [--dry-run] [--exclude PATTERN]...  copy data/raw, data/survey and the database to pcloud:sieve (rclone)
  sync-pull [--no-db]             fetch them from pcloud:sieve into data/ (for collaborators)
  status-page                     refresh the Datasets section of docs/data-map.html
  build                           rebuild data/graph from the latest snapshots of datasets in sources.toml
  budget-history NAME             run the agent tool, e.g. "parks"
"""
import sys
import time

from . import cvvs, graph, load, primegov, samples, socrata, status, stpoc, survey, tools
from .http import Client


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd, args = argv[0], argv[1:]
    t = time.time()
    if cmd == "survey":
        print(f"wrote {survey.run(Client())}")
    elif cmd == "survey-filters":
        print(f"wrote {survey.run_filters(Client())}")
    elif cmd == "snapshot" and len(args) >= 2:
        print(socrata.snapshot(Client(), args[0], args[1], " ".join(args[2:]) or None))
    elif cmd == "samples":
        print(f"wrote {samples.build(Client())}")
    elif cmd == "stpoc-sample":
        import datetime as dt
        since = dt.date.fromisoformat(args[0]) if args else dt.date.today() - dt.timedelta(days=365)
        rows, listed = stpoc.sample(Client(), since)
        samples.OUT.mkdir(exist_ok=True)
        samples._write("stpoc_agendas", rows)
        print(f"wrote {len(rows)} agenda items from {len({r['meeting_date'] for r in rows})} of {listed} meetings")
        docs = stpoc.fetch_documents(Client(), since)
        samples._write("stpoc_documents", docs)
        print(f"wrote {len(docs)} documents ({sum(1 for d in docs if d['chars'] < 500)} look scanned and need OCR)")
    elif cmd == "snapshot-by-month" and len(args) >= 3:
        print(socrata.snapshot_by_month(Client(timeout=600), args[0], args[1], args[2],
                                        max_parts=int(args[3]) if len(args) > 3 else None))
    elif cmd == "snapshot-by-value":
        print(socrata.snapshot_by_month(Client(timeout=600), args[0], args[1], args[2], by="value",
                                        max_parts=int(args[3]) if len(args) > 3 else None))
    elif cmd == "compress":
        from . import raw
        tb = ta = 0
        if not args:
            raise SystemExit("name the dataset ids to compress, e.g. compress pggv-e4fn")
        for c in sorted(p for ds in args for p in raw.ROOT.glob(f"socrata/*/{ds}/*/COMPLETE.json")):
            b, a = raw.compress(c.parent)
            tb, ta = tb + b, ta + a
        print(f"compressed {tb / 1e9:.2f} GB -> {ta / 1e9:.2f} GB")
    elif cmd == "primegov-meetings":
        print(primegov.meeting_lists(Client(), range(int(args[0]), int(args[1]) + 1)))
    elif cmd == "primegov-agendas":
        print(primegov.fetch_agendas(Client(), range(int(args[0]), int(args[1]) + 1),
                                     limit=int(args[2]) if len(args) > 2 else None))
    elif cmd == "primegov-attachments":
        print(primegov.fetch_attachments(Client(timeout=300), range(int(args[0]), int(args[1]) + 1),
                                         title_prefix=args[2] if len(args) > 2 and args[2] else None,
                                         limit=int(args[3]) if len(args) > 3 else None))
    elif cmd == "votes":
        import datetime as dt
        if len(args) >= 2:
            print(cvvs.fetch_all(Client(timeout=300), dt.date.fromisoformat(args[0]), dt.date.fromisoformat(args[1]),
                                 job_name=args[2] if len(args) > 2 else "cvvs-votes",
                                 limit=int(args[3]) if len(args) > 3 else None))
        else:
            print(cvvs.fetch_all(Client(timeout=300), limit=int(args[0]) if args else None))
    elif cmd == "sync":
        from . import sync
        excl = [args[i + 1] for i, a in enumerate(args) if a == "--exclude" and i + 1 < len(args)]
        raise SystemExit(sync.push(db="--no-db" not in args, dry_run="--dry-run" in args, exclude=excl))
    elif cmd == "sync-pull":
        from . import sync
        raise SystemExit(sync.pull(db="--no-db" not in args))
    elif cmd == "status-page":
        print(f"wrote {status.write()}")
    elif cmd == "build":
        db = graph.open_db(fresh=True)
        graph.ensure_indexes(db, load.labels())
        print(f"loaded {load.load_all(db)}")
        db.close()
    elif cmd == "budget-history":
        print(tools.budget_history(" ".join(args)))
    else:
        print(__doc__)
        return 1
    print(f"({time.time() - t:.1f}s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
