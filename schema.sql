-- Fresh SQLite schema for AushadhiGuard.
-- database.initialize_database() handles seed records, credentials, and migrations.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS medicines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    stock INTEGER NOT NULL CHECK (stock >= 0),
    daily_usage INTEGER NOT NULL CHECK (daily_usage >= 0),
    lead_time INTEGER NOT NULL CHECK (lead_time >= 0)
);

CREATE TABLE IF NOT EXISTS pharmacists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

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
    legacy_approval INTEGER NOT NULL DEFAULT 0
        CHECK (legacy_approval IN (0, 1)),
    FOREIGN KEY (medicine_id) REFERENCES medicines(id)
);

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
);

CREATE TABLE IF NOT EXISTS purchase_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_request_id INTEGER NOT NULL,
    batch_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    received_by TEXT NOT NULL,
    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (purchase_request_id) REFERENCES purchase_requests(id),
    FOREIGN KEY (batch_id) REFERENCES medicine_batches(id)
);

CREATE INDEX IF NOT EXISTS idx_medicine_batches_medicine_expiry
    ON medicine_batches (medicine_id, expiry_date);

CREATE INDEX IF NOT EXISTS idx_purchase_receipts_request
    ON purchase_receipts (purchase_request_id);
