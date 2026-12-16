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


def calculate_inventory(medicine):
    record = dict(medicine)
    record["medicine"] = record["name"]
    record["reorder_point"] = (
        record["daily_usage"] * record["lead_time"]
    )
    record.setdefault("usable_stock", record["stock"])
    record["low_stock"] = record["usable_stock"] <= record["reorder_point"]
    record["provisional_reorder_quantity"] = max(
        0,
        record["reorder_point"] - record["usable_stock"],
    )
    record["status"] = "LOW STOCK" if record["low_stock"] else "SUFFICIENT"
    return record


def check_inventory():
    alerts = []

    for medicine in medicines:
        missing_fields = {"name", "stock", "daily_usage", "lead_time"} - medicine.keys()
        if missing_fields:
            raise ValueError(f"Invalid medicine record: missing {sorted(missing_fields)}")
        for field in ("stock", "daily_usage", "lead_time"):
            value = medicine[field]
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value < 0
            ):
                raise ValueError(
                    f"Invalid numeric values for medicine {medicine.get('name', 'Unknown')}"
                )
        if not isinstance(medicine["name"], str) or not medicine["name"].strip():
            raise ValueError("Medicine name must be a non-empty string")

        record = calculate_inventory(medicine)
        if record["low_stock"]:
            alerts.append({
                "medicine": record["name"],
                "current_stock": medicine["stock"],
                "reorder_point": record["reorder_point"],
                "provisional_reorder_quantity": record[
                    "provisional_reorder_quantity"
                ],
                "status": record["status"],
            })

    return alerts