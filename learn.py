import os
import asyncio
from dotenv import load_dotenv
from hindsight_client import Hindsight

load_dotenv()

async def main():
    api_key = os.getenv("HINDSIGHT_API_KEY")

    if not api_key:
        print("ERROR: Hindsight API key is missing.")
        return

    client = Hindsight(
        base_url=os.getenv(
            "HINDSIGHT_API_URL",
            "https://api.hindsight.ai"
        ),
        api_key=api_key
    )

    try:
        print("\nAushadhiGuard AI - Learning System\n")

        medicine = input("Enter medicine name: ").strip()
        quantity = input("Enter purchased quantity: ").strip()
        outcome = input("What happened after purchasing? ").strip()

        if not medicine or not quantity or not outcome:
            print("Please complete all three fields.")
            return

        if not quantity.isdigit() or int(quantity) <= 0:
            print("Please enter a valid positive quantity.")
            return

        experience = (
            f"Medicine: {medicine}. "
            f"Purchased quantity: {quantity} units. "
            f"Actual outcome: {outcome}. "
            "Consider this outcome when making future "
            "inventory purchasing recommendations."
        )

        await client.aretain(
            bank_id="aushadhiguard-pharmacy",
            content=experience
        )

        print("\nSUCCESS! Experience saved to Hindsight.")
        print("AushadhiGuard can recall this experience later.")

    except Exception as error:
        print("\nCould not save the experience.")
        print("Error:", error)

    finally:
         client.close()


asyncio.run(main())