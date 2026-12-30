"""CLI: ``python -m ingest`` (from threshold/backend).

  python -m ingest              fetch every source into the configured database, then rescore
  python -m ingest --snapshot   fetch every source and write threshold/data/snapshot/*.csv + manifest.json
  python -m ingest --load-snapshot   load the snapshot into the database, then rescore
  python -m ingest --backtest   also store full CRW station history (region_history) for the backtest
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def main(argv: list[str] | None = None) -> int:
    from config import snapshot_path

    from .runner import SOURCES

    parser = argparse.ArgumentParser(prog="python -m ingest", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot", action="store_true", help="write CSV snapshot instead of the database")
    parser.add_argument("--load-snapshot", action="store_true", help="load the CSV snapshot into the database")
    parser.add_argument("--dir", default=None, help="snapshot folder (default: threshold/data/snapshot or SNAPSHOT_DIR)")
    parser.add_argument("--sources", default=",".join(SOURCES), help=f"comma-separated subset of {', '.join(SOURCES)}")
    parser.add_argument("--backtest", action="store_true",
                        help="also store each CRW station's full daily history in region_history")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    directory = Path(args.dir) if args.dir else snapshot_path()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    unknown = set(sources) - set(SOURCES)
    if unknown:
        parser.error(f"unknown sources: {sorted(unknown)}")

    if args.snapshot:
        from .runner import collect
        from .snapshot import write_snapshot

        data = collect(sources=sources)
        manifest = write_snapshot(data, directory)
        print(json.dumps(manifest, indent=2))
        total = sum(n for entry in manifest["sources"].values() for n in entry["files"].values())
        return 0 if total > 0 else 1

    from database import engine, init_db

    init_db()
    from seed import seed

    seed(engine)
    if args.load_snapshot:
        from .snapshot import load_snapshot

        result = load_snapshot(engine, directory)
        if result is None:
            print(f"No snapshot manifest in {directory}", file=sys.stderr)
            return 1
    else:
        from .runner import run_ingestion

        result = run_ingestion(engine, sources=sources, backtest=True if args.backtest else None)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
