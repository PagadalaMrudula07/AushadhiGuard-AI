import argparse
import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from database import (
    DEFAULT_DB_PATH,
    get_connection,
    initialize_database,
    initialize_postgres_schema,
)


TABLE_COLUMNS = {
    "medicines": ("id", "name", "stock", "daily_usage", "lead_time"),
    "pharmacists": (
        "id",
        "username",
        "password_salt",
        "password_hash",
        "created_at",
    ),
    "purchase_requests": (
        "id",
        "medicine_id",
        "quantity",
        "status",
        "requested_by",
        "decision_by",
        "decision_note",
        "created_at",
        "decided_at",
        "legacy_approval",
    ),
    "medicine_batches": (
        "id",
        "medicine_id",
        "batch_number",
        "quantity",
        "expiry_date",
        "received_at",
        "received_by",
    ),
    "purchase_receipts": (
        "id",
        "purchase_request_id",
        "batch_id",
        "quantity",
        "received_by",
        "received_at",
    ),
}

TIMESTAMP_COLUMNS = {
    "pharmacists": ("created_at",),
    "purchase_requests": ("created_at", "decided_at"),
    "medicine_batches": ("received_at",),
    "purchase_receipts": ("received_at",),
}


def convert_value(table, column, value):
    if value is None:
        return None
    if column in TIMESTAMP_COLUMNS.get(table, ()):
        return datetime.fromisoformat(value)
    if table == "medicine_batches" and column == "expiry_date":
        return date.fromisoformat(value)
    return value


def migrate(sqlite_path):
    if not os.getenv("DATABASE_URL"):
        raise RuntimeError("Set DATABASE_URL to the destination PostgreSQL database")
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")

    initialize_database(sqlite_path)
    source = sqlite3.connect(sqlite_path)
    source.row_factory = sqlite3.Row
    target = get_connection()
    copied = {}
    try:
        initialize_postgres_schema(target)
        populated_tables = []
        for table in TABLE_COLUMNS:
            count = target.execute(
                f"SELECT COUNT(*) AS count FROM {table}"
            ).fetchone()["count"]
            if count:
                populated_tables.append(table)
        if populated_tables:
            raise RuntimeError(
                "Destination PostgreSQL tables are not empty: "
                + ", ".join(populated_tables)
            )

        for table, columns in TABLE_COLUMNS.items():
            column_list = ", ".join(columns)
            placeholders = ", ".join("?" for _ in columns)
            rows = source.execute(
                f"SELECT {column_list} FROM {table} ORDER BY id"
            ).fetchall()
            for row in rows:
                values = tuple(
                    convert_value(table, column, row[column])
                    for column in columns
                )
                target.execute(
                    f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})",
                    values,
                )
            copied[table] = len(rows)

        for table in ("medicines", "pharmacists", "purchase_requests",
                      "medicine_batches", "purchase_receipts"):
            target.execute(
                f"""
                SELECT setval(
                    pg_get_serial_sequence('{table}', 'id'),
                    COALESCE(MAX(id), 1),
                    COUNT(*) > 0
                )
                FROM {table}
                """
            )
        target.commit()
    except Exception:
        target.rollback()
        raise
    finally:
        source.close()
        target.close()

    return copied


def main():
    parser = argparse.ArgumentParser(
        description="Copy AushadhiGuard SQLite data into an empty PostgreSQL database"
    )
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="source SQLite database path",
    )
    args = parser.parse_args()
    counts = migrate(args.sqlite)
    print("PostgreSQL import complete:")
    for table, count in counts.items():
        print(f"- {table}: {count} row(s)")


if __name__ == "__main__":
    main()
