#!/usr/bin/env python3
"""Check that every real data source still answers in the format the parsers expect.

Run on a machine with internet access (the deploy, or your laptop), from threshold/:

    python scripts/check_sources.py                    # all sources
    python scripts/check_sources.py --sources noaa_crw # one source

It fetches each configured item once (every CRW station, every Open-Meteo
point, the Mauna Loa CO2 file, the GDELT queries, every charity EIN), runs the
same parse() the app uses, and prints row counts, the first rows and every
error. Nothing is written to the database. Exit code 1 if anything failed, so
it can gate a deploy. CRW station file names in backend/ingest/config.py are
marked GUESS: fix any that 404 here (or override with CRW_STATIONS). The
ERDDAP chlorophyll dataset (ERDDAP_CHL_DATASET) and the CalCOFI dataset and
variable names (CALCOFI_*) are defaults that need the same check.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from ingest.common import make_client  # noqa: E402
from ingest.runner import SOURCES, collect  # noqa: E402

ATTRS = {
    "noaa_crw": ["crw"],
    "open_meteo_marine": ["open_meteo"],
    "noaa_gml_co2": ["co2"],
    "gdelt_doc": ["gdelt_daily", "gdelt_articles"],
    "propublica_nonprofits": ["propublica"],
    "noaa_coastwatch_chl": ["chlorophyll"],
    "calcofi_bottle": ["calcofi"],
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sources", default=",".join(SOURCES), help=f"comma-separated subset of {', '.join(SOURCES)}")
    parser.add_argument("--show", type=int, default=3, help="rows to print per source")
    parser.add_argument(
        "--find-crw-stations",
        metavar="WORDS",
        help="list CRW virtual-station files whose names contain any of these comma-separated words, then exit",
    )
    args = parser.parse_args(argv)
    if args.find_crw_stations:
        return find_crw_stations([w.strip().lower() for w in args.find_crw_stations.split(",") if w.strip()])
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    unknown = set(sources) - set(SOURCES)
    if unknown:
        parser.error(f"unknown sources: {sorted(unknown)}")

    with make_client() as client:
        data = collect(client=client, sources=sources)

    failed = False
    for source in sources:
        errors = data.errors.get(source, [])
        total = 0
        print(f"== {source}")
        for attr in ATTRS[source]:
            rows = getattr(data, attr)
            total += len(rows)
            print(f"   {attr}: {len(rows)} rows")
            for row in rows[: args.show]:
                print("     ", json.dumps(row, default=str)[:300])
        for err in errors:
            print(f"   ERROR {err}")
        if errors or total == 0:
            failed = True
            if total == 0 and not errors:
                print("   ERROR no rows parsed")
        print(f"   {'FAIL' if (errors or total == 0) else 'OK'}")
    return 1 if failed else 0


CRW_VS_DATA_PAGE = "https://coralreefwatch.noaa.gov/product/vs/data.php"


def find_crw_stations(words: list[str]) -> int:
    """Print CRW station file names that match any word.

    The data folder has no directory listing, so the names come from CRW's
    station data page, which links every station's ``data/<name>.txt`` file.
    """
    import re

    with make_client() as client:
        response = client.get(CRW_VS_DATA_PAGE)
    if response.status_code != 200:
        print(f"CRW station page answered HTTP {response.status_code}: {CRW_VS_DATA_PAGE}")
        return 1
    names = sorted(set(re.findall(r'data/([A-Za-z0-9_\-]+)\.txt', response.text)))
    print(f"{len(names)} station files linked from {CRW_VS_DATA_PAGE}")
    print("ALL: " + ", ".join(names))
    for word in words:
        hits = [n for n in names if word in n.lower()]
        print(f"== {word}: {', '.join(hits) if hits else 'no match'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
