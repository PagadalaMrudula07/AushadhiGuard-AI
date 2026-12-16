import os
from dotenv import load_dotenv
from google import genai
from hindsight_client import Hindsight
from inventory import medicines, check_inventory

load_dotenv()

# Connect Gemini
gemini = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

# Connect Hindsight
memory = Hindsight(
    base_url=os.getenv(
        "HINDSIGHT_API_URL",
        "https://api.hindsight.ai"
    ),
    api_key=os.getenv("HINDSIGHT_API_KEY")
)

print("\nWelcome to AushadhiGuard AI!")
print("Analyzing inventory with Hindsight memory...\n")

# Step 1: Analyze current inventory
alerts = check_inventory()

print("INVENTORY ALERTS:")

for alert in alerts:
    print(
        f"{alert['medicine']} - {alert['status']}"
    )

# Step 2: Retrieve relevant Hindsight memories
print("\nRetrieving previous purchasing experiences...")

try:
    results = memory.recall(
        bank_id="aushadhiguard-pharmacy",
        query=(
    "Previous purchasing experiences involving "
    "Paracetamol, Cetirizine, and ORS. "
    "Include unused stock, excess inventory, "
    "purchasing mistakes, and lessons learned."
)

    )

    previous_memories = "\n".join(
        result.text for result in results.results
    )

    print("\nPREVIOUS MEMORIES:")
    print(previous_memories or "No relevant memories found.")

except Exception as error:
    print("Hindsight memory retrieval failed:", error)
    previous_memories = "Memory unavailable."

# Step 3: Combine inventory and memory
prompt = f"""
You are AushadhiGuard AI, an intelligent pharmacy
inventory decision-support agent.

CURRENT MEDICINE INVENTORY:
{medicines}

LOW-STOCK ALERTS:
{alerts}

RETRIEVED HINDSIGHT MEMORIES:
{previous_memories}

YOUR TASKS:

1. Analyze current medicine shortages.
2. Consider previous purchasing mistakes.
3. Explain how historical experiences affect
   current recommendations.
4. Prioritize medicines needing attention.
5. Recommend practical inventory actions.

IMPORTANT RULES:

- Use only the provided inventory information.
- Never invent stock quantities.
- Do not invent historical memories.
- Explain which previous experience influenced
  your recommendation.
- If memories are unavailable, say so.
- Do not automatically place purchase orders.
- All purchases require pharmacist approval.
"""

# Step 4: Generate memory-aware recommendations
try:
    response = gemini.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt
    )

    print("\nMEMORY-AWARE AI RECOMMENDATIONS:\n")
    print(response.text)

except Exception as error:
    print("Gemini analysis failed:", error)
    # Close the Hindsight connection
try:
    memory.close()
except Exception as error:
    print("Hindsight cleanup warning:", error)