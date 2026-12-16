medicines = [
    {
        "name": "Paracetamol",
        "stock": 20,
        "daily_usage": 10,
        "lead_time": 5
    },
    {
        "name": "Amoxicillin",
        "stock": 150,
        "daily_usage": 8,
        "lead_time": 4
    },
    {
        "name": "Cetirizine",
        "stock": 15,
        "daily_usage": 5,
        "lead_time": 6
    },
    {
        "name": "ORS",
        "stock": 100,
        "daily_usage": 12,
        "lead_time": 3
    }
]


def check_inventory():
    alerts = []

    for medicine in medicines:
        reorder_point = (
            medicine["daily_usage"] *
            medicine["lead_time"]
        )

        if medicine["stock"] <= reorder_point:
            alerts.append({
                "medicine": medicine["name"],
                "current_stock": medicine["stock"],
                "reorder_point": reorder_point,
                "status": "LOW STOCK"
            })

    return alerts