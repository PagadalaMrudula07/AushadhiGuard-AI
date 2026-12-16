import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

import hindsight_integration


class FakeHindsight:
    def __init__(self):
        self.retained = None
        self.recalled = None
        self.closed = False

    def retain(self, **kwargs):
        self.retained = kwargs
        return {"id": "memory-1"}

    def recall(self, **kwargs):
        self.recalled = kwargs
        return SimpleNamespace(
            results=[
                SimpleNamespace(text="A previous purchase left excess stock."),
                SimpleNamespace(text=""),
            ]
        )

    def close(self):
        self.closed = True


class HindsightIntegrationTests(unittest.TestCase):
    def test_missing_api_key_returns_configuration_error(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as raised:
                hindsight_integration.create_client()

        self.assertEqual(raised.exception.status_code, 503)

    def test_records_and_recalls_pharmacist_reported_history(self):
        client = FakeHindsight()
        with patch(
            "hindsight_integration.create_client",
            return_value=client,
        ):
            hindsight_integration.record_purchase_experience(
                medicine="Paracetamol",
                purchased_quantity=40,
                outcome="12 units remained unused.",
                pharmacist="pharmacist",
            )
            memories = hindsight_integration.recall_purchase_experiences(
                "Paracetamol purchase outcomes"
            )

        self.assertEqual(
            client.retained["bank_id"],
            hindsight_integration.BANK_ID,
        )
        self.assertIn("12 units remained unused.", client.retained["content"])
        self.assertEqual(client.retained["metadata"]["reported_by"], "pharmacist")
        self.assertEqual(client.recalled["query"], "Paracetamol purchase outcomes")
        self.assertEqual(memories, ["A previous purchase left excess stock."])
        self.assertTrue(client.closed)

    def test_upstream_recall_failure_is_reported_as_gateway_error(self):
        client = FakeHindsight()
        client.recall = lambda **kwargs: (_ for _ in ()).throw(
            RuntimeError("service unavailable")
        )
        with patch(
            "hindsight_integration.create_client",
            return_value=client,
        ):
            with self.assertRaises(HTTPException) as raised:
                hindsight_integration.recall_purchase_experiences("test")

        self.assertEqual(raised.exception.status_code, 502)
        self.assertTrue(client.closed)


if __name__ == "__main__":
    unittest.main()
