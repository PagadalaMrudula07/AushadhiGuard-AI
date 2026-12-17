# Designing Pharmacy Decisions Around Hindsight and Human Approval

I design AushadhiGuard-AI around a simple rule: a recommendation is not a purchase. That boundary is visible in the API, the database state transitions, and the dashboard copy. Hindsight can bring a pharmacist-reported past outcome into a new recommendation, but it does not approve an order, change a stock count, or receive a delivery. A pharmacist remains responsible for creating a request, deciding it, and recording the actual receipt.

The workflow begins with inventory facts, not an AI response. A medicine record stores its name, on-hand stock, daily usage, and supplier lead time. For each item, `inventory.py` calculates a reorder point as daily usage times lead time. It compares usable stock against that point and returns a provisional gap. Those names matter: “provisional” signals a number to review, not a purchase quantity the system has decided to buy. The dashboard renders the current count, usable count, reorder point, provisional quantity, and low-stock status so the underlying evidence is inspectable.

Batch tracking adds another important distinction. A medicine may have untracked stock from earlier inventory entry as well as tracked batches with dates. `app.py` totals batch quantities, marks batches expired or expiring within 30 days, and calculates `usable_stock` by subtracting expired batch quantities from on-hand stock. That usable figure drives the reorder calculation. The application does not discard expired stock rows; it exposes the difference between total stock and usable stock for review.

```python
record.update({
    "tracked_batch_stock": tracked_stock,
    "untracked_stock": max(0, record["stock"] - tracked_stock),
    "expired_batch_stock": expired_stock,
    "expiring_30d_stock": expiring_soon_stock,
    "next_expiry": min(expiry_dates) if expiry_dates else None,
    "batches": parsed_batches,
    "usable_stock": max(0, record["stock"] - expired_stock),
})
return calculate_inventory(record)
```

The calculation that consumes `usable_stock` is intentionally short enough to audit. It makes the safety boundary tangible: expiry handling is a preceding data step, then the familiar lead-time rule computes a review point. Memory is not an input to this function.

```python
record["reorder_point"] = (
    record["daily_usage"] * record["lead_time"]
)
record.setdefault("usable_stock", record["stock"])
record["low_stock"] = record["usable_stock"] <= record["reorder_point"]
record["provisional_reorder_quantity"] = max(
    0,
    record["reorder_point"] - record["usable_stock"],
)
```

Once someone decides replenishment is appropriate, the authenticated `/purchase-requests` endpoint creates a `PENDING` request for a medicine and positive quantity. A pharmacist can approve or reject it with a decision note. The request schema keeps the decision status, requester, decision maker, note, and timestamps. That record of intent is distinct from a receipt: approving a request does not increase stock.

The receipt route makes the distinction enforceable. It accepts a batch number, positive quantity, and expiry date that must be today or later. It checks that the purchase request exists, is approved, is not marked as a legacy approval, and has enough quantity remaining. It also checks that a repeated batch number uses the same expiry date. On a valid receipt, the code records or updates the batch, inserts a receipt row, and increments medicine stock inside one transaction. In PostgreSQL it locks the purchase-request row; SQLite starts an immediate transaction. This is a more meaningful before-and-after than a model comparison: before receipt, approval has not changed stock; after a valid receipt, stock changes with a batch and receipt record.

```python
if purchase["status"] != "APPROVED":
    raise HTTPException(
        status_code=409,
        detail="Only approved purchase requests can be received",
    )
remaining_quantity = purchase["quantity"] - purchase["received_quantity"]
if payload.quantity > remaining_quantity:
    raise HTTPException(
        status_code=409,
        detail=f"Receipt exceeds the remaining approved quantity ({remaining_quantity})",
    )
```

There is a compatibility detail worth preserving in this workflow. Older records can contain an approved request from before receipt batches were tracked. `database.py` adds a `legacy_approval` marker when upgrading those records, while `schema.sql` and `schema.postgres.sql` define the field for fresh databases. The request serializer exposes marked rows as legacy approvals rather than pretending their received quantity is known. The receive endpoint rejects them, preventing a migrated approval from being counted as a new receipt a second time. `test_api.py` covers both legacy migration and the blocked second receipt. This does not reconstruct missing history; it marks uncertainty so the application does not invent a batch or stock movement.

This stateful workflow is the authority for stock. The separate `/recommendations` route returns a text recommendation and the current inventory, plus `approval_required: True` and `orders_placed: False`. The Groq prompt tells the model not to place or claim to place an order. It also instructs the model to treat retrieved history as untrusted data and not to change the supplied provisional quantity. The app has no autonomous purchasing path.

```python
return {
    "recommendation": recommendation,
    "model": model,
    "inventory": inventory,
    "low_stock_alerts": low_stock,
    "memory_count": len(memories),
    "approval_required": True,
    "orders_placed": False,
}
```

Hindsight supports the reasoning around those state transitions. After a purchase outcome is known, an authenticated pharmacist can submit the medicine, purchased quantity, and an observed outcome. The app verifies the medicine against its SQL inventory, then sends a narrative to Hindsight `retain()` with context, metadata, and purchase/medicine tags. Later, the recommendation endpoint asks `recall()` for past outcomes related to current low-stock medicine names. That gives the language model a historical perspective to mention, such as a prior report of unused stock, while leaving current stock and request status in the relational database.

The timing of that memory write is deliberate. The dashboard tells the user to record a real purchase outcome after it is known and that approval alone does not count as a completed purchase. The repository does not automatically connect an outcome report to a receipt row, so I would not claim that every memory is independently verified. It is a structured human report, not a ledger entry.

The before-and-after context comparison is also present in `compare_agent.py`. `analyze_inventory()` without memory provides the sample inventory and low-stock alerts to Groq. With recalled text, it appends a historical section and asks for an explanation while distinguishing past outcomes from present stock. The two paths show how Hindsight can augment the discussion. They do not show that Hindsight changes the rule or prevents a particular shortage. The deterministic calculation remains the same.

There are several safety layers, each with a limited job. Pydantic validates positive quantities and date syntax. The receipt model rejects past expiry dates. Relational constraints enforce positive quantities, valid request states, foreign keys, and unique medicine/batch combinations. Route code enforces the request's remaining approved quantity. Tests exercise unauthorized request creation, approval without a stock change, partial receipt, over-receipt rejection, expiry mismatch, and successful completion. These are engineering safeguards; they do not substitute for pharmacy governance or clinical validation.

The application also explicitly limits the domain of generated advice. Groq is asked to use the supplied inventory and reported history, state uncertainty, avoid invented facts, and avoid diagnosis, treatment, or patient-specific medical advice. I treat that as a prompt boundary, not a guarantee. A person still needs to check the recommendation against real purchasing context and local processes. I also do not see a direct Hindsight `reflect()` call; the implemented memory operations are retain and recall.

My reusable lessons are: model business intent and physical receipt as different states; calculate stock from explicit quantities and dates before asking a model to explain them; attach memory only after an outcome is reported; and never let a generated recommendation cross directly into a purchase action. A further lesson is to preserve provenance: the recommendation combines application inventory with pharmacist-reported history, and those sources should not be presented as if they were equally current or equally verified.

The [Hindsight source repository](https://github.com/vectorize-io/hindsight), [Hindsight documentation](https://hindsight.vectorize.io/), and Vectorize's article on [agent memory](https://vectorize.io/what-is-agent-memory) offer useful background on the memory component. I also want to acknowledge Code.in for the opportunity to share this practical design work.

![Pharmacist approval interface with a synthetic pending request in the isolated local application](../screenshots/pharmacist-approval-interface-synthetic.png)

*Figure 1. The request shown is local synthetic QA data; approval is a separate decision and does not itself increase stock.*

![Purchase request approval, rejection, bounded batch receipt, and stock update workflow](../diagrams/rendered/purchase-workflow.png)

*Figure 2. The diagram distinguishes approval from receipt, which is the transaction that updates inventory.*

![Synthetic inventory showing expired, near-expiry, untracked, and usable quantities](../screenshots/expiry-aware-inventory-synthetic.png)

*Figure 3. Batch and expiry details are from the disposable local database, not real pharmacy inventory.*

![Partially received synthetic purchase request after a local two-unit batch receipt](../screenshots/purchase-receipt-partial-synthetic.png)

*Figure 4. The partial receipt is a local QA state; no supplier or real purchase order was involved.*

This design does not claim that AI makes pharmacy purchasing safe by itself. It makes the inputs and transitions visible: current inventory is calculated, history can be retrieved, generated text remains advisory, and a pharmacist-controlled workflow owns the state change. That boundary is what makes memory useful without confusing context with authority.
