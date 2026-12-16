import os
import time
from dotenv import load_dotenv
from google import genai
from hindsight_client import Hindsight
from inventory import check_inventory

load_dotenv()

gemini = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

memory = Hindsight(
    base_url=os.getenv(
        "HINDSIGHT_API_URL",
        "https://api.hindsight.ai"
    ),
    api_key=os.getenv("HINDSIGHT_API_KEY")
)

BANK_ID = "aushadhiguard-pharmacy"


def run_agent_cycle():
    print("\nAushadhiGuard AI - Autonomous Monitoring")
    print("Checking medicine inventory...\n")

    alerts = check_inventory()

    if not alerts:
        print("No low-stock medicines detected.")
        return

    print(f"Detected {len(alerts)} low-stock medicines.")

    for alert in alerts:
        print(f"- {alert['medicine']}: {alert['status']}")

    try:
        results = memory.recall(
            bank_id=BANK_ID,
            query=(
                "Previous medicine purchasing mistakes, "
                "unused inventory, shortages, and lessons learned."
            )
        )

        previous_memories = "\n".join(
            item.text for item in results.results
        )

    except Exception as error:
        print("Hindsight unavailable:", error)
        previous_memories = "Memory unavailable."

    prompt = f"""
    You are AushadhiGuard AI, an autonomous
    pharmacy inventory decision-support agent.

    CURRENT LOW-STOCK ALERTS:
    {alerts}

    HINDSIGHT MEMORIES:
    {previous_memories}

    TASKS:
    1. Prioritize medicine shortages.
    2. Consider relevant previous purchasing mistakes.
    3. Explain how memories influence recommendations.
    4. Recommend safe inventory management actions.
    5. Require pharmacist approval for all purchases.

    Do not invent inventory data.
    Do not automatically place purchase orders.
    """

    try:
        response = gemini.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )

        print("\nAI AGENT RECOMMENDATIONS:\n")
        print(response.text)

    except Exception as error:
        print("Gemini analysis failed:", error)


try:
    run_agent_cycle()
    print("\nInventory monitoring completed successfully!")

finally:
    memory.close()