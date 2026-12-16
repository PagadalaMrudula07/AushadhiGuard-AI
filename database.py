import os
import sqlite3
import hashlib
import secrets
from pathlib import Path


DEFAULT_DB_PATH = Path(
    os.getenv("AUSHADHIGUARD_DB", "aushadhiguard.db")
)

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

INTEGRITY_ERRORS = (sqlite3.IntegrityError,) + (
    (psycopg.IntegrityError,) if psycopg is not None else ()
)

DEFAULT_MEDICINES = [
    ("Paracetamol", 20, 10, 5),
    ("Amoxicillin", 150, 8, 4),
    ("Cetirizine", 15, 5, 6),
    ("ORS", 100, 12, 3),
]


def translate_postgres_sql(query):
    if query.strip().upper() == "BEGIN IMMEDIATE":
        return "BEGIN"
    return query.replace("?", "%s")


class PostgresConnection:
    is_postgres = True

    def __init__(self, connection):
        self._connection = connection

    def execute(self, query, parameters=()):
        return self._connection.execute(
            translate_postgres_sql(query),
            parameters,
        )

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def get_connection():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        if psycopg is None:
            raise RuntimeError(
                "DATABASE_URL is set but psycopg is not installed"
            )
        return PostgresConnection(
            psycopg.connect(database_url, row_factory=dict_row)
        )

    connection = sqlite3.connect(DEFAULT_DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_postgres_schema(connection):
    if psycopg is None:
        raise RuntimeError(
            "DATABASE_URL is set but psycopg is not installed"
        )

    schema_path = Path(__file__).with_name("schema.postgres.sql")
    for statement in schema_path.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            connection.execute(statement)

    columns = {
        row["column_name"]
        for row in connection.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
                AND table_name = 'purchase_requests'
            """
        ).fetchall()
    }
    if "legacy_approval" not in columns:
        connection.execute(
            """
            ALTER TABLE purchase_requests
            ADD COLUMN legacy_approval SMALLINT NOT NULL DEFAULT 0
                CHECK (legacy_approval IN (0, 1))
            """
        )
        connection.execute(
            """
            UPDATE purchase_requests
            SET legacy_approval = 1
            WHERE status = 'APPROVED'
            """
        )


def initialize_postgres_database():
    if psycopg is None:
        raise RuntimeError(
            "DATABASE_URL is set but psycopg is not installed"
        )

    connection = get_connection()
    try:
        initialize_postgres_schema(connection)
        existing = connection.execute(
            "SELECT COUNT(*) AS count FROM medicines"
        ).fetchone()["count"]
        if existing == 0:
            for medicine in DEFAULT_MEDICINES:
                connection.execute(
                    """
                    INSERT INTO medicines (name, stock, daily_usage, lead_time)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT (name) DO NOTHING
                    """,
                    medicine,
                )

        pharmacist = connection.execute(
            "SELECT id FROM pharmacists WHERE username = 'pharmacist'"
        ).fetchone()
        if pharmacist is None:
            password = os.getenv("PHARMACIST_PASSWORD")
            if not password:
                raise RuntimeError(
                    "Set PHARMACIST_PASSWORD before initializing PostgreSQL"
                )
            salt = secrets.token_hex(16)
            password_hash = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                100_000,
            ).hex()
            connection.execute(
                """
                INSERT INTO pharmacists (username, password_salt, password_hash)
                VALUES (?, ?, ?)
                ON CONFLICT (username) DO NOTHING
                """,
                ("pharmacist", salt, password_hash),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(db_path=None):
    if db_path is None and os.getenv("DATABASE_URL"):
        initialize_postgres_database()
        return

    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS medicines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                stock INTEGER NOT NULL CHECK (stock >= 0),
                daily_usage INTEGER NOT NULL CHECK (daily_usage >= 0),
                lead_time INTEGER NOT NULL CHECK (lead_time >= 0)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS pharmacists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS purchase_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                status TEXT NOT NULL CHECK (
                    status IN ('PENDING', 'APPROVED', 'REJECTED')
                ),
                requested_by TEXT NOT NULL,
                decision_by TEXT,
                decision_note TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                decided_at TEXT,
                FOREIGN KEY (medicine_id) REFERENCES medicines(id)
            )
            """
        )
        purchase_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(purchase_requests)"
            ).fetchall()
        }
        if "legacy_approval" not in purchase_columns:
            connection.execute(
                """
                ALTER TABLE purchase_requests
                ADD COLUMN legacy_approval INTEGER NOT NULL DEFAULT 0
                CHECK (legacy_approval IN (0, 1))
                """
            )
            connection.execute(
                """
                UPDATE purchase_requests
                SET legacy_approval = 1
                WHERE status = 'APPROVED'
                """
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS medicine_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER NOT NULL,
                batch_number TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                expiry_date TEXT NOT NULL,
                received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                received_by TEXT NOT NULL,
                UNIQUE (medicine_id, batch_number),
                FOREIGN KEY (medicine_id) REFERENCES medicines(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS purchase_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                purchase_request_id INTEGER NOT NULL,
                batch_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                received_by TEXT NOT NULL,
                received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (purchase_request_id) REFERENCES purchase_requests(id),
                FOREIGN KEY (batch_id) REFERENCES medicine_batches(id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_medicine_batches_medicine_expiry
            ON medicine_batches (medicine_id, expiry_date)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_purchase_receipts_request
            ON purchase_receipts (purchase_request_id)
            """
        )
        existing = connection.execute(
            "SELECT COUNT(*) AS count FROM medicines"
        ).fetchone()["count"]
        if existing == 0:
            connection.executemany(
                """
                INSERT INTO medicines (name, stock, daily_usage, lead_time)
                VALUES (?, ?, ?, ?)
                """,
                DEFAULT_MEDICINES,
            )
        pharmacist = connection.execute(
            "SELECT id FROM pharmacists WHERE username = 'pharmacist'"
        ).fetchone()
        if pharmacist is None:
            password = os.getenv("PHARMACIST_PASSWORD", "ChangeMe123!")
            salt = secrets.token_hex(16)
            password_hash = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                100_000,
            ).hex()
            connection.execute(
                """
                INSERT INTO pharmacists (username, password_salt, password_hash)
                VALUES (?, ?, ?)
                """,
                ("pharmacist", salt, password_hash),
            )
        connection.commit()
    finally:
        connection.close()


def serialize_medicine(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "stock": row["stock"],
        "daily_usage": row["daily_usage"],
        "lead_time": row["lead_time"],
    }
