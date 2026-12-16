import argparse
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

from database import (
    get_connection,
    initialize_database,
    serialize_medicine,
)
from gemini_recommendations import generate_recommendation
from hindsight_integration import recall_purchase_experiences
from inventory import calculate_inventory


DEFAULT_INTERVAL_SECONDS = 300


def load_inventory():
    initialize_database()
    connection = get_connection()
    try:
        rows = connection.execute(
            "SELECT * FROM medicines ORDER BY name"
        ).fetchall()
        return [
            calculate_inventory(serialize_medicine(row))
            for row in rows
        ]
    finally:
        connection.close()


def build_memory_query(alerts):
    names = [item["name"] for item in alerts]
    return (
        "Pharmacist-reported past purchase outcomes for "
        + ", ".join(names)
        + "; look for shortages, excess or unused stock, and lessons learned."
    )


def run_agent_cycle(
    inventory_loader=load_inventory,
    memory_recaller=recall_purchase_experiences,
    recommendation_generator=generate_recommendation,
    verbose=True,
):
    inventory = inventory_loader()
    alerts = [item for item in inventory if item["low_stock"]]
    result = {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inventory": inventory,
        "alerts": alerts,
        "memories": [],
        "recommendation": None,
        "model": None,
        "orders_placed": False,
    }

    if verbose:
        print(f"\n[{result['checked_at']}] AushadhiGuard inventory check")

    if not alerts:
        if verbose:
            print("No low-stock medicines detected.")
        return result

    if verbose:
        print(f"Detected {len(alerts)} low-stock medicine(s):")
        for item in alerts:
            print(
                f"- {item['name']}: stock={item['stock']}, "
                f"reorder_point={item['reorder_point']}, "
                f"provisional_quantity={item['provisional_reorder_quantity']}"
            )

    memories = memory_recaller(build_memory_query(alerts))
    recommendation, model = recommendation_generator(inventory, memories)

    result.update({
        "memories": memories,
        "recommendation": recommendation,
        "model": model,
        "approval_required": True,
    })

    if verbose:
        print(f"\nRetrieved {len(memories)} relevant Hindsight memory item(s).")
        print(f"\nGemini recommendation ({model}):")
        print(recommendation)
        print("\nNo order was placed. Any purchase requires pharmacist approval.")

    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Monitor the AushadhiGuard SQLite inventory"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--once",
        action="store_true",
        help="run one check (the default)",
    )
    mode.add_argument(
        "--watch",
        action="store_true",
        help="keep checking at the configured interval",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_INTERVAL_SECONDS,
        help=f"seconds between watch cycles (default: {DEFAULT_INTERVAL_SECONDS})",
    )
    args = parser.parse_args(argv)
    if args.interval <= 0:
        parser.error("--interval must be greater than zero")
    return args


def error_message(error):
    return getattr(error, "detail", None) or str(error)


def main(argv=None):
    args = parse_args(argv)
    try:
        initialize_database()
    except Exception as error:
        print(f"Inventory database initialization failed: {error}", file=sys.stderr)
        return 1

    stopped = threading.Event()

    def request_stop(signum, frame):
        stopped.set()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    while not stopped.is_set():
        try:
            run_agent_cycle()
        except Exception as error:
            print(
                f"Monitoring cycle failed: {error_message(error)}",
                file=sys.stderr,
            )
            if not args.watch:
                return 1

        if not args.watch:
            return 0

        print(
            f"\nNext check in {args.interval} seconds. "
            "Press Ctrl+C to stop."
        )
        stopped.wait(args.interval)

    print("\nMonitoring stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
