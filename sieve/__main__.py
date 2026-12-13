"""python -m sieve <command>

  survey                          list every dataset on the LA portals with row counts -> data/survey/
  survey-filters                  count filtered views whose parent isn't public (e.g. 311 by year)
  snapshot DOMAIN DATASET [WHERE] save a dataset (or a SoQL WHERE subset) losslessly to data/raw
  samples                         a few hundred random rows per expected dataset -> samples/
  build                           rebuild data/graph from the latest snapshots of datasets in sources.toml
  budget-history NAME             run the agent tool, e.g. "parks"
"""
import sys
import time

from . import graph, load, samples, socrata, survey, tools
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
