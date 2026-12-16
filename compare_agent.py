import os
from dotenv import load_dotenv
from google import genai
from hindsight_client import Hindsight
from inventory import medicines, check_inventory

load_dotenv()

BANK_ID = "aushadhiguard-pharmacy"
MODEL = "gemini-3.5-flash-lite"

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


def analyze_inventory(memories=None):
    alerts = check_inventory()

    prompt = f"""
You are AushadhiGuard AI, a pharmacy inventory
decision-support agent.

CURRENT INVENTORY:
{medicines}

LOW-STOCK ALERTS:
{alerts}

Analyze the inventory and provide:

1. Medicines requiring attention.
2. Reorder points.
3. Suggested provisional reorder quantities.
4. Reasons for the recommendations.
5. Risks that require pharmacist review.

Use the following simplified demo formula:

Reorder point = daily usage * supplier lead time

Provisional reorder quantity =
max(0, reorder point - current stock)

Use the supplied inventory values exactly.

Do not invent stock information.

Do not automatically place purchase orders.

All recommendations require pharmacist approval.
"""

    if memories:
        prompt += f"""

RELEVANT HINDSIGHT MEMORIES:
{memories}

Explain how these historical experiences influence
the current recommendation.

Do not claim that memory changes a reorder quantity
unless a justified calculation supports that change.

Distinguish historical outcomes from current stock.
"""

    response = gemini.models.generate_content(
        model=MODEL,
        contents=prompt
    )

    return response.text


try:
    print("\n" + "=" * 50)
    print("AUSHADHIGUARD AI - MEMORY COMPARISON")
    print("=" * 50)

    print("\nSTEP 1: ANALYSIS WITHOUT HINDSIGHT\n")

    baseline = analyze_inventory()

    print(baseline)

    print("\n" + "=" * 50)
    print("STEP 2: RETRIEVING HINDSIGHT MEMORIES")
    print("=" * 50)

    results = memory.recall(
        bank_id=BANK_ID,
        query=(
            "Previous purchasing outcomes involving "
            "Paracetamol, Cetirizine, excess inventory, "
            "unused stock and purchasing mistakes."
        )
    )

    memories = "\n".join(
        item.text for item in results.results
    )

    print("\nRETRIEVED MEMORIES:\n")
    print(memories or "No memories found.")

    if not memories:
        print(
            "\nComparison stopped: no memories "
            "were retrieved."
        )
    else:
        print("\n" + "=" * 50)
        print("STEP 3: ANALYSIS WITH HINDSIGHT")
        print("=" * 50)

        improved = analyze_inventory(memories)

        print("\nMEMORY-AWARE RECOMMENDATIONS:\n")
        print(improved)

        print("\n" + "=" * 50)
        print("COMPARISON COMPLETED")
        print("=" * 50)

except Exception as error:
    print("\nComparison failed:", error)

finally:
    memory.close()