import unittest

import auto_agent


class AutoAgentTests(unittest.TestCase):
    def test_cycle_uses_database_snapshot_memories_and_gemini(self):
        snapshot = [
            {
                "name": "Paracetamol",
                "stock": 20,
                "daily_usage": 10,
                "lead_time": 5,
                "low_stock": True,
                "reorder_point": 50,
                "provisional_reorder_quantity": 30,
            },
            {
                "name": "Amoxicillin",
                "stock": 150,
                "daily_usage": 8,
                "lead_time": 4,
                "low_stock": False,
                "reorder_point": 32,
                "provisional_reorder_quantity": 0,
            },
        ]
        seen_queries = []
        seen_generation = []

        def recall(query):
            seen_queries.append(query)
            return ["Past Paracetamol stock was unused."]

        def recommend(inventory, memories):
            seen_generation.append((inventory, memories))
            return "Review Paracetamol; pharmacist approval required.", "test-model"

        result = auto_agent.run_agent_cycle(
            inventory_loader=lambda: snapshot,
            memory_recaller=recall,
            recommendation_generator=recommend,
            verbose=False,
        )

        self.assertEqual([item["name"] for item in result["alerts"]], ["Paracetamol"])
        self.assertIn("Paracetamol", seen_queries[0])
        self.assertEqual(seen_generation[0], (snapshot, result["memories"]))
        self.assertEqual(result["model"], "test-model")
        self.assertTrue(result["approval_required"])
        self.assertFalse(result["orders_placed"])

    def test_no_alerts_does_not_call_external_ai_services(self):
        snapshot = [{
            "name": "ORS",
            "stock": 100,
            "daily_usage": 12,
            "lead_time": 3,
            "low_stock": False,
            "reorder_point": 36,
            "provisional_reorder_quantity": 0,
        }]

        def fail_if_called(*args):
            self.fail("External AI service called when there are no alerts")

        result = auto_agent.run_agent_cycle(
            inventory_loader=lambda: snapshot,
            memory_recaller=fail_if_called,
            recommendation_generator=fail_if_called,
            verbose=False,
        )

        self.assertEqual(result["alerts"], [])
        self.assertIsNone(result["recommendation"])
        self.assertFalse(result["orders_placed"])

    def test_watch_mode_is_opt_in(self):
        self.assertFalse(auto_agent.parse_args([]).watch)
        args = auto_agent.parse_args(["--watch", "--interval", "60"])
        self.assertTrue(args.watch)
        self.assertEqual(args.interval, 60)


if __name__ == "__main__":
    unittest.main()
