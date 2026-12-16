from inventory import check_inventory

alerts = check_inventory()

print("AushadhiGuard AI - Inventory Alerts")

for alert in alerts:
    print(
        f"{alert['medicine']}: "
        f"{alert['status']} "
        f"(Stock: {alert['current_stock']}, "
        f"Reorder point: {alert['reorder_point']})"
    )