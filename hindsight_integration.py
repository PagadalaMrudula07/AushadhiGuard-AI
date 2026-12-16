import os

from fastapi import HTTPException, status


BANK_ID = os.getenv("HINDSIGHT_BANK_ID", "aushadhiguard-pharmacy")


def create_client():
    api_key = os.getenv("HINDSIGHT_API_KEY")
    if not api_key or api_key.strip().lower() in {
        "your_hindsight_api_key",
        "paste_your_hindsight_api_key_here",
    }:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Hindsight is not configured; set HINDSIGHT_API_KEY.",
        )

    try:
        from hindsight_client import Hindsight
    except ImportError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Hindsight client dependency is not installed.",
        ) from error

    return Hindsight(
        base_url=os.getenv("HINDSIGHT_API_URL", "https://api.hindsight.ai"),
        api_key=api_key,
    )


def record_purchase_experience(
    medicine,
    purchased_quantity,
    outcome,
    pharmacist,
):
    client = create_client()
    try:
        return client.retain(
            bank_id=BANK_ID,
            content=(
                f"Confirmed pharmacy purchase experience. "
                f"Medicine: {medicine}. "
                f"Purchased quantity: {purchased_quantity} units. "
                f"Observed outcome: {outcome}. "
                "This is a pharmacist-reported historical outcome; "
                "consider it as context for future inventory recommendations."
            ),
            context=f"Reported by pharmacist {pharmacist}.",
            metadata={
                "medicine": medicine,
                "purchased_quantity": str(purchased_quantity),
                "reported_by": pharmacist,
                "record_type": "purchase_experience",
            },
            tags=["pharmacy-purchase", f"medicine:{medicine.lower()}"],
        )
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Hindsight could not save the purchase experience.",
        ) from error
    finally:
        client.close()


def recall_purchase_experiences(query):
    client = create_client()
    try:
        response = client.recall(
            bank_id=BANK_ID,
            query=query,
            max_tokens=1200,
            tags=["pharmacy-purchase"],
        )
        memories = [
            item.text.strip()
            for item in getattr(response, "results", [])
            if getattr(item, "text", "").strip()
        ]
        return memories
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Hindsight could not retrieve purchase experiences.",
        ) from error
    finally:
        client.close()
