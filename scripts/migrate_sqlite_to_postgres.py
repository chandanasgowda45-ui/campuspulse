import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, MetaData, Table
from database.models import metadata as target_metadata


BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
load_dotenv(BASE_DIR / ".env")


TABLES = [
    "rooms", "timetable_entries", "occupancy_readings", "energy_readings",
    "solar_generation_estimates", "alerts", "alert_responses",
    "virtual_relay_events", "ai_predictions", "anomaly_records",
    "esg_reports", "decision_events", "simulation_runs", "overrides",
    "application_settings", "settings", "users", "audit_log", "events",
    "engine_readings",
]


def copy_table(source, target, table_name):
    source_metadata = MetaData()
    table = Table(table_name, source_metadata, autoload_with=source)
    with source.connect() as source_connection:
        rows = source_connection.execute(table.select()).mappings().all()
    if not rows:
        return 0
    with target.begin() as connection:
        connection.execute(table.delete())
        connection.execute(table.insert(), [dict(row) for row in rows])
    return len(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite",
                        default=str(BASE_DIR / "campuspulse.db"))
    parser.add_argument("--postgres",
                        default=os.getenv("TEST_DATABASE_URL")
                        or os.getenv("DATABASE_URL"))
    args = parser.parse_args()
    if not args.postgres or args.postgres.startswith("sqlite"):
        parser.error("A PostgreSQL target DATABASE_URL or TEST_DATABASE_URL is required")

    source_engine = create_engine(f"sqlite:///{args.sqlite}")
    if args.postgres.startswith("postgresql://"):
        args.postgres = args.postgres.replace(
            "postgresql://", "postgresql+psycopg://", 1
        )
    target_engine = create_engine(
        args.postgres,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )
    target_metadata.create_all(target_engine)
    inspector = inspect(target_engine)
    print("Target tables:", ", ".join(inspector.get_table_names()))
    for table_name in TABLES:
        try:
            count = copy_table(source_engine, target_engine, table_name)
        except Exception as error:
            print(f"{table_name}: skipped ({error})")
            continue
        print(f"{table_name}: {count} rows")
    source_engine.dispose()
    target_engine.dispose()


if __name__ == "__main__":
    main()
