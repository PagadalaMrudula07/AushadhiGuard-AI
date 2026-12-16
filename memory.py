import os
from dotenv import load_dotenv
from hindsight_client import Hindsight

load_dotenv()

client = Hindsight(
    base_url=os.getenv(
        "HINDSIGHT_API_URL",
        "https://api.hindsight.ai"
    ),
    api_key=os.getenv("HINDSIGHT_API_KEY")
)

bank_id = "aushadhiguard-pharmacy"

print("Connecting to Hindsight...")

# Store a sample pharmacy experience
client.retain(
    bank_id=bank_id,
    content=(
        "A pharmacy previously purchased 300 strips "
        "of Paracetamol. Actual demand was lower "
        "than expected, leaving 120 unused strips. "
        "Future purchasing decisions should consider "
        "this excess inventory."
    )
)

print("Memory stored successfully!")

# Retrieve the previous experience
results = client.recall(
    bank_id=bank_id,
    query="What happened during the previous Paracetamol purchase?"
)

print("\nRetrieved memories:")
print(results)