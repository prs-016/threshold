"""
nuke_snowflake_data.py
Drops every THRESHOLD table in the configured Snowflake schema.

This is destructive and cannot be undone. It does nothing unless you pass
--yes. Without --yes it prints the tables it would drop and exits.

    python threshold/scripts/snowflake/nuke_snowflake_data.py          # dry run
    python threshold/scripts/snowflake/nuke_snowflake_data.py --yes    # really drop
"""
import argparse
import os
import sys
import urllib.parse

TABLES = [
    "KEELING_CURVE", "CALCOFI_OBSERVATIONS", "SCRIPPS_PIER", "SST_OBSERVATIONS",
    "CORAL_BLEACHING_ALERTS", "OCEAN_COLOR", "HUMANITARIAN_FUNDING",
    "HDX_FUNDING_NEEDS", "HISTORICAL_DISASTERS", "WORLD_BANK_DISASTER_COSTS",
    "RELIEFWEB_REPORTS", "GDELT_ATTENTION", "SCIENTIFIC_EVENTS",
    "CHARITY_REGISTRY", "CHARITY_REGIONAL_PRESENCE", "GIVEWELL_IMPACT",
    "REGIONS", "FUNDING_ROUNDS", "COUNTERFACTUAL_CASES", "CHARITIES",
    "NEWS_ARTICLES", "MEDIA_ATTENTION", "SOLANA_TRANSACTIONS", "REGION_FEATURES",
    "APP_META", "NEWS_REPORTS", "STRIPE_TRANSACTIONS",
]


def load_env():
    env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Drop all THRESHOLD tables in Snowflake.")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Actually drop the tables. Without this flag the script only lists them.",
    )
    args = parser.parse_args(argv)

    load_env()
    sf_db = os.environ.get("SNOWFLAKE_DATABASE", "THRESHOLD_DB")
    sf_schema = os.environ.get("SNOWFLAKE_SCHEMA", "PUBLIC")

    print(f"Target: {sf_db}.{sf_schema}")
    print(f"Tables that will be dropped ({len(TABLES)}):")
    for table in TABLES:
        print(f"  - {table}")

    if not args.yes:
        print("\nDry run only. Re-run with --yes to drop these tables.")
        return 0

    missing = [k for k in ("SNOWFLAKE_USER", "SNOWFLAKE_PASSWORD", "SNOWFLAKE_ACCOUNT") if not os.environ.get(k)]
    if missing:
        print(f"Missing env vars: {', '.join(missing)}", file=sys.stderr)
        return 1

    from sqlalchemy import create_engine, text

    sf_user = os.environ["SNOWFLAKE_USER"]
    sf_pass = urllib.parse.quote_plus(os.environ["SNOWFLAKE_PASSWORD"])
    sf_account = os.environ["SNOWFLAKE_ACCOUNT"]
    sf_wh = os.environ.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH")
    engine = create_engine(
        f"snowflake://{sf_user}:{sf_pass}@{sf_account}/{sf_db}/{sf_schema}?warehouse={sf_wh}"
    )

    failures = 0
    with engine.connect() as conn:
        for table in TABLES:
            try:
                conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
                conn.commit()
                print(f"Dropped: {table}")
            except Exception as exc:  # keep going so one failure doesn't stop the rest
                failures += 1
                print(f"Failed to drop {table}: {exc}", file=sys.stderr)

    print(f"\nDone. {len(TABLES) - failures} dropped, {failures} failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
