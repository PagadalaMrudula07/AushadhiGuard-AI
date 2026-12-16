import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ["AUSHADHIGUARD_DB"] = tempfile.mktemp(
    suffix=".db",
    prefix="aushadhiguard-test-",
)

from fastapi.testclient import TestClient

from app import app
from database import (
    get_connection,
    initialize_database,
    translate_postgres_sql,
)


class InventoryApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        initialize_database()

    def setUp(self):
        cls = type(self)
        cls.client = TestClient(app)

    def test_health_and_seed_inventory(self):
        with TestClient(app) as client:
            health = client.get("/health")
            dashboard = client.get("/")
            inventory = client.get("/inventory")

        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("AushadhiGuard AI", dashboard.text)
        self.assertIn("Inventory", dashboard.text)
        self.assertIn('id="inventory-search"', dashboard.text)
        self.assertIn('id="inventory-filter"', dashboard.text)
        self.assertIn('id="theme-toggle"', dashboard.text)
        self.assertIn(':root[data-theme="dark"]', dashboard.text)
        names = {item["name"] for item in inventory.json()}
        self.assertEqual(
            names,
            {"Paracetamol", "Amoxicillin", "Cetirizine", "ORS"},
        )

    def test_alerts_include_reorder_quantities(self):
        with TestClient(app) as client:
            response = client.get("/inventory/alerts")

        self.assertEqual(response.status_code, 200)
        alerts = {item["medicine"]: item for item in response.json()}
        self.assertEqual(set(alerts), {"Paracetamol", "Cetirizine"})
        self.assertEqual(
            alerts["Paracetamol"]["provisional_reorder_quantity"],
            30,
        )

    def test_create_duplicate_and_validation(self):
        with TestClient(app) as client:
            client.post(
                "/auth/login",
                json={
                    "username": "pharmacist",
                    "password": os.getenv(
                        "PHARMACIST_PASSWORD",
                        "ChangeMe123!",
                    ),
                },
            )
            duplicate = client.post(
                "/inventory",
                json={
                    "name": "Paracetamol",
                    "stock": 10,
                    "daily_usage": 5,
                    "lead_time": 3,
                },
            )
            invalid = client.post(
                "/inventory",
                json={
                    "name": "Invalid",
                    "stock": -1,
                    "daily_usage": 2,
                    "lead_time": 3,
                },
            )

        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(invalid.status_code, 422)

    def test_purchase_stock_changes_only_after_bounded_batch_receipts(self):
        with TestClient(app) as client:
            unauthorized = client.post(
                "/purchase-requests",
                json={"medicine_id": 1, "quantity": 10},
            )
            login = client.post(
                "/auth/login",
                json={
                    "username": "pharmacist",
                    "password": os.getenv(
                        "PHARMACIST_PASSWORD",
                        "ChangeMe123!",
                    ),
                },
            )
            medicine_before = client.get("/inventory/1").json()
            created = client.post(
                "/purchase-requests",
                json={"medicine_id": 1, "quantity": 10},
            )
            approved = client.post(
                f"/purchase-requests/{created.json()['id']}/approve",
                json={"note": "Verified by pharmacist"},
            )
            medicine_after_approval = client.get("/inventory/1").json()
            expired_receipt = client.post(
                f"/purchase-requests/{created.json()['id']}/receive",
                json={
                    "batch_number": f"TEST-{created.json()['id']}",
                    "quantity": 1,
                    "expiry_date": (date.today() - timedelta(days=1)).isoformat(),
                },
            )
            partial = client.post(
                f"/purchase-requests/{created.json()['id']}/receive",
                json={
                    "batch_number": f"TEST-{created.json()['id']}",
                    "quantity": 4,
                    "expiry_date": "2099-12-31",
                },
            )
            over_receipt = client.post(
                f"/purchase-requests/{created.json()['id']}/receive",
                json={
                    "batch_number": f"TEST-{created.json()['id']}",
                    "quantity": 7,
                    "expiry_date": "2099-12-31",
                },
            )
            mismatched_expiry = client.post(
                f"/purchase-requests/{created.json()['id']}/receive",
                json={
                    "batch_number": f"TEST-{created.json()['id']}",
                    "quantity": 1,
                    "expiry_date": "2099-12-30",
                },
            )
            completed = client.post(
                f"/purchase-requests/{created.json()['id']}/receive",
                json={
                    "batch_number": f"TEST-{created.json()['id']}",
                    "quantity": 6,
                    "expiry_date": "2099-12-31",
                },
            )
            medicine_after_receipts = client.get("/inventory/1").json()

        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(login.status_code, 200)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "APPROVED")
        self.assertEqual(approved.json()["received_quantity"], 0)
        self.assertEqual(approved.json()["remaining_quantity"], 10)
        self.assertEqual(
            medicine_after_approval["stock"],
            medicine_before["stock"],
        )
        self.assertEqual(expired_receipt.status_code, 422)
        self.assertEqual(partial.status_code, 200)
        self.assertEqual(partial.json()["status"], "PARTIALLY RECEIVED")
        self.assertEqual(partial.json()["remaining_quantity"], 6)
        self.assertEqual(over_receipt.status_code, 409)
        self.assertEqual(mismatched_expiry.status_code, 409)
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.json()["status"], "RECEIVED")
        self.assertEqual(completed.json()["remaining_quantity"], 0)
        self.assertEqual(
            medicine_after_receipts["stock"],
            medicine_before["stock"] + 10,
        )
        self.assertEqual(medicine_after_receipts["tracked_batch_stock"], 10)
        self.assertEqual(
            medicine_after_receipts["untracked_stock"],
            medicine_before["stock"],
        )

    def test_batch_schema_migration_preserves_legacy_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "legacy.db"
            connection = sqlite3.connect(db_path)
            connection.execute(
                """
                CREATE TABLE medicines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    stock INTEGER NOT NULL CHECK (stock >= 0),
                    daily_usage INTEGER NOT NULL CHECK (daily_usage >= 0),
                    lead_time INTEGER NOT NULL CHECK (lead_time >= 0)
                )
                """
            )
            connection.execute(
                "INSERT INTO medicines (name, stock, daily_usage, lead_time) VALUES (?, ?, ?, ?)",
                ("Legacy medicine", 23, 3, 5),
            )
            connection.execute(
                """
                CREATE TABLE purchase_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    medicine_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    requested_by TEXT NOT NULL,
                    decision_by TEXT,
                    decision_note TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    decided_at TEXT,
                    FOREIGN KEY (medicine_id) REFERENCES medicines(id)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO purchase_requests (
                    medicine_id, quantity, status, requested_by
                )
                VALUES (1, 7, 'APPROVED', 'pharmacist')
                """
            )
            connection.commit()
            connection.close()

            initialize_database(db_path)

            connection = sqlite3.connect(db_path)
            medicine = connection.execute(
                "SELECT stock FROM medicines WHERE name = ?",
                ("Legacy medicine",),
            ).fetchone()
            batches = connection.execute(
                "SELECT COUNT(*) FROM medicine_batches"
            ).fetchone()[0]
            legacy_approval = connection.execute(
                "SELECT legacy_approval FROM purchase_requests"
            ).fetchone()[0]
            connection.close()

        self.assertEqual(medicine[0], 23)
        self.assertEqual(batches, 0)
        self.assertEqual(legacy_approval, 1)

    def test_sql_schema_creates_current_database_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "schema.db"
            connection = sqlite3.connect(db_path)
            schema = Path(__file__).with_name("schema.sql").read_text(
                encoding="utf-8"
            )
            connection.executescript(schema)
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            purchase_columns = {
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info(purchase_requests)"
                )
            }
            foreign_keys_enabled = connection.execute(
                "PRAGMA foreign_keys"
            ).fetchone()[0]
            connection.close()

        self.assertTrue(
            {
                "medicines",
                "pharmacists",
                "purchase_requests",
                "medicine_batches",
                "purchase_receipts",
            }.issubset(tables)
        )
        self.assertIn("legacy_approval", purchase_columns)
        self.assertEqual(foreign_keys_enabled, 1)

    def test_postgres_adapter_translates_placeholders_and_write_lock(self):
        self.assertEqual(
            translate_postgres_sql(
                "SELECT id FROM medicines WHERE id = ?"
            ),
            "SELECT id FROM medicines WHERE id = %s",
        )
        self.assertEqual(
            translate_postgres_sql("BEGIN IMMEDIATE"),
            "BEGIN",
        )
        postgres_schema = Path(__file__).with_name(
            "schema.postgres.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("GENERATED BY DEFAULT AS IDENTITY", postgres_schema)
        self.assertIn("expiry_date DATE NOT NULL", postgres_schema)

    def test_legacy_approved_request_cannot_be_received_again(self):
        with TestClient(app) as client:
            client.post(
                "/auth/login",
                json={
                    "username": "pharmacist",
                    "password": os.getenv(
                        "PHARMACIST_PASSWORD",
                        "ChangeMe123!",
                    ),
                },
            )
            stock_before = client.get("/inventory/1").json()["stock"]
            created = client.post(
                "/purchase-requests",
                json={"medicine_id": 1, "quantity": 5},
            )
            request_id = created.json()["id"]
            client.post(
                f"/purchase-requests/{request_id}/approve",
                json={"note": "Historical approval"},
            )
            connection = get_connection()
            connection.execute(
                "UPDATE purchase_requests SET legacy_approval = 1 WHERE id = ?",
                (request_id,),
            )
            connection.commit()
            connection.close()

            response = client.post(
                f"/purchase-requests/{request_id}/receive",
                json={
                    "batch_number": f"LEGACY-{request_id}",
                    "quantity": 5,
                    "expiry_date": "2099-12-31",
                },
            )
            request = next(
                item
                for item in client.get("/purchase-requests").json()
                if item["id"] == request_id
            )
            stock_after = client.get("/inventory/1").json()["stock"]

        self.assertEqual(response.status_code, 409)
        self.assertEqual(request["status"], "LEGACY APPROVAL")
        self.assertTrue(request["legacy_approval"])
        self.assertIsNone(request["remaining_quantity"])
        self.assertEqual(stock_after, stock_before)

    def test_purchase_experience_requires_auth_and_records_observed_outcome(self):
        with TestClient(app) as client:
            unauthorized = client.post(
                "/purchase-experiences",
                json={
                    "medicine": "Paracetamol",
                    "purchased_quantity": 20,
                    "outcome": "10 units remained unused after one month.",
                },
            )
            client.post(
                "/auth/login",
                json={
                    "username": "pharmacist",
                    "password": os.getenv(
                        "PHARMACIST_PASSWORD",
                        "ChangeMe123!",
                    ),
                },
            )
            with patch("app.record_purchase_experience") as record:
                saved = client.post(
                    "/purchase-experiences",
                    json={
                        "medicine": "paracetamol",
                        "purchased_quantity": 20,
                        "outcome": "10 units remained unused after one month.",
                    },
                )
            with patch(
                "app.recall_purchase_experiences",
                return_value=["10 units remained unused after one month."],
            ):
                recalled = client.get(
                    "/purchase-experiences?medicine=Paracetamol"
                )

        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(saved.json()["status"], "recorded")
        record.assert_called_once_with(
            medicine="Paracetamol",
            purchased_quantity=20,
            outcome="10 units remained unused after one month.",
            pharmacist="pharmacist",
        )
        self.assertEqual(
            recalled.json()["memories"],
            ["10 units remained unused after one month."],
        )

    def test_recommendations_require_auth_and_do_not_change_stock(self):
        with TestClient(app) as client:
            unauthorized = client.post("/recommendations")
            client.post(
                "/auth/login",
                json={
                    "username": "pharmacist",
                    "password": os.getenv(
                        "PHARMACIST_PASSWORD",
                        "ChangeMe123!",
                    ),
                },
            )
            stock_before = {
                item["id"]: item["stock"]
                for item in client.get("/inventory").json()
            }
            with patch(
                "app.recall_purchase_experiences",
                return_value=["Previous excess stock was unused."],
            ) as recall, patch(
                "app.generate_recommendation",
                return_value=(
                    "Review Paracetamol. No order has been placed.",
                    "test-model",
                ),
            ) as generate, patch.dict(
                os.environ,
                {"GEMINI_API_KEY": "test-key"},
            ):
                response = client.post("/recommendations")
            stock_after = {
                item["id"]: item["stock"]
                for item in client.get("/inventory").json()
            }

        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["model"], "test-model")
        self.assertEqual(result["memory_count"], 1)
        self.assertTrue(result["approval_required"])
        self.assertFalse(result["orders_placed"])
        self.assertEqual(stock_before, stock_after)
        recall.assert_called_once()
        generate.assert_called_once()

    def test_recommendations_fail_fast_when_gemini_is_not_configured(self):
        with TestClient(app) as client:
            client.post(
                "/auth/login",
                json={
                    "username": "pharmacist",
                    "password": os.getenv(
                        "PHARMACIST_PASSWORD",
                        "ChangeMe123!",
                    ),
                },
            )
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
                with patch("app.recall_purchase_experiences") as recall:
                    response = client.post("/recommendations")

        self.assertEqual(response.status_code, 503)
        recall.assert_not_called()


if __name__ == "__main__":
    unittest.main()
