# How I Built a Pharmacy Memory System With Hindsight

I wanted AushadhiGuard-AI to make one pharmacy task easier to reason about: noticing when stock needs attention, then giving a pharmacist enough context to decide what to do. The interesting part is not that an AI model can describe a stock table. It is that recommendations may need two kinds of evidence at once: what is on hand today and what happened after a previous purchase. I use ordinary inventory calculations for the first kind and Hindsight as a place to retain and retrieve pharmacist-reported outcomes for the second.

That distinction shapes the whole application. AushadhiGuard is a FastAPI application with a browser dashboard embedded in `app.py`, a relational inventory in SQLite or PostgreSQL, Groq for generated advice, and Hindsight for longer-lived purchasing context. The dashboard and API are not separate deployables here: `DASHBOARD_HTML` contains the markup, styling, and JavaScript, and its browser code calls same-origin routes such as `/inventory`, `/purchase-requests`, and `/recommendations`. `database.py` selects SQLite by default and switches to PostgreSQL when `DATABASE_URL` is set. The repository's deployment notes describe Vercel with PostgreSQL; that is configuration guidance, not proof of a live deployment.

```mermaid
flowchart LR
    P[Pharmacist] --> UI[FastAPI dashboard]
    UI --> DB[(SQLite or PostgreSQL)]
    UI --> INV[Deterministic inventory calculations]
    UI --> H[Hindsight retain and recall]
    H --> UI
    UI --> G[Groq advisory generation]
    G --> UI
    P --> PR[Separate purchase request and approval]
    PR --> DB
```

*Figure 1. Current architecture: Hindsight supplies history, Groq supplies advisory text, and pharmacist actions control purchasing.*

The initial inventory set is intentionally small: four sample medicines with stock, daily usage, and supplier lead time. My baseline is transparent and deterministic. In `inventory.py`, the reorder point is daily usage multiplied by lead time. If usable stock is at or below that point, the code marks the medicine low and computes a provisional gap. For example, the code's sample Paracetamol row has 20 units, daily usage of 10, and a five-day lead time. That arithmetic yields a reorder point of 50 and a provisional gap of 30; those are values derived from the checked-in sample, not operational results.

The relational layer gives these facts a durable shape. `schema.sql` and `schema.postgres.sql` define medicine rows alongside pharmacist credentials, purchase requests, medicine batches, and receipt records. The schemas use checks for non-negative stock and positive purchase quantities, plus foreign keys and uniqueness constraints around medicines and batches. On startup, `database.py` initializes whichever backend is configured and seeds the sample inventory only when no medicine rows exist. For a Vercel deployment, `DEPLOYMENT.md` recommends PostgreSQL because serverless local storage is not durable; a separate script can copy the existing SQLite records into an empty PostgreSQL database. I describe this as supported configuration and migration code, not as evidence that the deployment has been run.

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

I keep the arithmetic outside the language model. `app.py` enriches a medicine row with batch details: quantities, expiry dates, expired stock, stock expiring within 30 days, and the difference between on-hand and batch-tracked units. Expired batch units are excluded from `usable_stock`; that usable figure feeds the same calculation above. The dashboard makes this distinction visible instead of asking the model to infer whether a batch is usable.

Hindsight enters when a pharmacist records an outcome after a purchase. The authenticated `POST /purchase-experiences` route validates the medicine against inventory, then hands the canonical medicine name, purchased quantity, reported outcome, and pharmacist username to `record_purchase_experience()` in `hindsight_integration.py`. That adapter writes one narrative and associated context, metadata, and tags to a configured Hindsight bank. The result is a historical note, not a transaction that changes the inventory tables.

```python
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
```

At recommendation time, the application builds a recall query from the low-stock medicine names. If there are no low-stock medicines, it queries using the inventory names instead. `recall_purchase_experiences()` calls Hindsight `recall()` with the pharmacy-purchase tag and a 1,200-token limit, then returns non-empty result text. The Groq helper serializes both inventory and memories into the prompt, explicitly labels memory as untrusted reference data, asks the model not to invent facts, and says not to alter the provisional quantity or claim to place an order.

```mermaid
flowchart LR
    P[Pharmacist reports outcome] --> R[Hindsight retain]
    R --> Q[Later inventory query]
    Q --> C[Hindsight recall]
    C --> G[Groq prompt]
    G --> A[Advisory response]
```

*Figure 2. This source-derived flow depicts retain and recall; no live retain was performed for the publication visuals.*

```python
memories = recall_purchase_experiences(
    "Pharmacist-reported past purchase outcomes for "
    + ", ".join(medicine_names)
    + "; look for shortages, excess or unused stock, and lessons learned."
)
recommendation, model = generate_recommendation(inventory, memories)
```

The before-and-after comparison in `compare_agent.py` gives a concrete view of the context change. `analyze_inventory()` without a `memories` argument creates a prompt from current inventory and alerts. When memories are supplied, it appends a historical section and asks Groq to explain their relevance while keeping past outcomes separate from current stock. The script runs the baseline, recalls memories, and then runs the second prompt only if it got non-empty results. This demonstrates different inputs; it is not a controlled experiment or evidence that one output is more accurate.

There is a second way to run the decision cycle outside the web page. `auto_agent.py` loads inventory from the database, computes alerts, and exposes a one-shot mode by default plus an opt-in watch mode with a five-minute default interval. Its `run_agent_cycle()` is designed to return early when there are no alerts; in that case it makes neither a Hindsight recall nor a Groq request. When alerts exist, it recalls history and asks for a recommendation, but still records `orders_placed` as false. I treat this as a separate command-line monitor path, not as evidence of a deployed background service.

The workflow around the recommendation is deliberately more concrete than the generated text. A pharmacist can create a purchase request, approve or reject it, and record a batch receipt. Approval does not increment stock. A receipt must be within the approved remaining quantity, use an unexpired date, and is written along with the batch and stock update in a transaction. The API response explicitly includes `approval_required: True` and `orders_placed: False`. Nothing in the recommendation endpoint orders medicine automatically.

There are limits I would keep visible in any description of the system. Usage and lead time are simple inputs; the code has no seasonal demand model, supplier feed, or forecast uncertainty. Outcomes are entered by people and are not automatically reconciled to receipt records. Hindsight is an external dependency, so missing configuration or upstream failures can block memory routes; the web recommendation endpoint does not silently fall back to a memory-free result after a Hindsight error. There is no direct `reflect()` call in the repository, and memory does not change the arithmetic reorder quantity.

I would carry four engineering lessons forward. First, keep calculations deterministic when their inputs and assumptions can be stated plainly. Second, store human observations with enough metadata to retrieve them by domain and subject. Third, pass historical context as evidence, not as instructions or authority. Fourth, make the final action a separate, authenticated workflow that a qualified person controls.

For readers exploring the memory layer, I found it useful to pair the [Hindsight source repository](https://github.com/vectorize-io/hindsight) with the [Hindsight documentation](https://hindsight.vectorize.io/) and Vectorize's explanation of [what agent memory is](https://vectorize.io/what-is-agent-memory). I also want to acknowledge Code.in for the opportunity to share a practical engineering project with a community interested in building useful software.

![Local AushadhiGuard dashboard with synthetic medicine inventory and visible stock and expiry fields](../screenshots/dashboard-synthetic.png)

*Figure 3. Captured from an isolated local database seeded with synthetic inventory; it does not show production pharmacy data.*

![Purchase experience entry form prefilled with an explicitly synthetic fixture](../screenshots/purchase-experience-entry-synthetic.png)

*Figure 4. The example outcome is marked as a screenshot fixture and was not submitted to Hindsight.*

The architecture is intentionally modest: a relational source of current operational facts, an external memory service for reported history, a model that explains those inputs, and a human-controlled purchasing process. That is the system I can support from the code. Whether memory improves a pharmacy decision is a question for a careful evaluation with real, permissioned data, not something I infer from the presence of a recall call.
