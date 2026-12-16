import unittest

import inventory


class InventoryTests(unittest.TestCase):
    def test_low_stock_alerts_include_reorder_quantities(self):
        alerts = inventory.check_inventory()
        by_name = {alert["medicine"]: alert for alert in alerts}

        self.assertEqual(set(by_name), {"Paracetamol", "Cetirizine"})
        self.assertEqual(by_name["Paracetamol"]["reorder_point"], 50)
        self.assertEqual(
            by_name["Paracetamol"]["provisional_reorder_quantity"], 30
        )
        self.assertEqual(by_name["Cetirizine"]["reorder_point"], 30)
        self.assertEqual(
            by_name["Cetirizine"]["provisional_reorder_quantity"], 15
        )

    def test_negative_stock_is_rejected(self):
        original = inventory.medicines
        self.addCleanup(setattr, inventory, "medicines", original)
        inventory.medicines = [{
            "name": "Test Medicine",
            "stock": -1,
            "daily_usage": 2,
            "lead_time": 3,
        }]

        with self.assertRaisesRegex(ValueError, "Invalid numeric values"):
            inventory.check_inventory()


if __name__ == "__main__":
    unittest.main()