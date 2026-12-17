# Building AushadhiGuard: Pharmacy Inventory Decisions with Hindsight, Groq, and Human Approval

Pharmacy inventory decisions involve more than counting boxes. A team needs to notice when stock may run short, account for expiry dates, remember what happened after earlier purchases, and decide whether replenishment is appropriate. AushadhiGuard-AI brings those concerns into one application, but deliberately keeps them in separate technical boundaries: deterministic code calculates inventory signals, Hindsight stores and retrieves pharmacist-reported purchasing outcomes, Groq generates advisory text, and a pharmacist-controlled workflow owns purchase decisions and receipts.

That separation is the central engineering choice. The application does not claim that a language model predicts demand, verifies a supplier, or places an order. It exposes evidence for review and keeps the state change in an authenticated workflow. This article combines the project's architecture, memory flow, FastAPI integration, purchase controls, and reliability lessons into one source-grounded account.

## Architecture: facts, context, advice, and action

AushadhiGuard is a FastAPI application with a browser dashboard embedded in `app.py`. The dashboard markup, styles, and JavaScript are served from the same application and call same-origin routes such as `/inventory`, `/purchase-requests`, and `/recommendations`. `database.py` uses SQLite by default and selects PostgreSQL when `DATABASE_URL` is configured. The repository includes database schemas, a SQLite-to-PostgreSQL migration utility, and deployment guidance; those files establish supported configuration, not a live deployment.

The current inventory facts live in relational tables: medicines, purchase requests, batches, and receipts. Hindsight is a separate store for narrative reports from pharmacists. Groq receives a current inventory snapshot and any recalled memory text to generate an explanation. The pharmacist remains responsible for creating, approving, rejecting, and receiving a purchase request.

![AushadhiGuard system architecture showing the dashboard, inventory database, Hindsight memory, Groq advice, and pharmacist-controlled purchasing](../diagrams/rendered/architecture.png)

*Figure 1. Source-derived architecture. Groq provides advisory text; it does not control purchasing.*

The application seeds a new local database with four sample medicines when no medicine rows exist. For a reproducible demo, the README describes using a fresh SQLite file outside the repository. The sample inventory is illustrative, not operational pharmacy data.

## Inventory calculations stay deterministic

`inventory.py` calculates the reorder point from daily usage and supplier lead time. It compares usable stock against that point and returns a provisional quantity. The model receives this computed snapshot; it does not perform the underlying arithmetic.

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

Batch handling adds expiry awareness before the calculation. `app.py` totals tracked batches, identifies expired and near-expiry stock, and computes usable stock by subtracting expired batch quantities from on-hand stock. The response exposes tracked and untracked quantities, so a pharmacist can see when batch records do not account for all recorded stock. This is a fixed-usage, fixed-lead-time rule, not a seasonal forecast or a demand-prediction model.

![Synthetic inventory view with stock and expiry details](../screenshots/dashboard-synthetic.png)

*Figure 2. Captured from a disposable local database seeded with synthetic inventory.*

![Synthetic expiry-aware inventory table showing batch and usable-stock details](../screenshots/expiry-aware-inventory-synthetic.png)

*Figure 3. Batch and expiry values come from the disposable local database, not real pharmacy inventory.*

The schemas add constraints around non-negative stock, positive request quantities, foreign keys, and medicine/batch uniqueness. On Vercel, the deployment notes recommend PostgreSQL because serverless local storage is not durable. PostgreSQL support and migration code are present in the repository, but no live PostgreSQL connection or production deployment was verified for this publication.

The application also has a command-line monitor path. `auto_agent.py` loads inventory, computes alerts, and runs once by default; an opt-in watch mode uses a five-minute default interval. Its `run_agent_cycle()` returns before making provider calls when no items are low. With alerts, it recalls history and requests Groq advice, but still reports that no orders were placed. This is a separate application path, not a deployed background service.

## Hindsight: retain an observed outcome, recall it later

The memory lifecycle begins after a purchase outcome is known. An authenticated pharmacist submits a medicine, purchased quantity, and reported outcome through `POST /purchase-experiences`. A Pydantic model validates required text and positive quantity; the route checks that the medicine exists and then calls `record_purchase_experience()` in `hindsight_integration.py`.

The request model strips whitespace after validating basic bounds. The endpoint performs a case-insensitive lookup and uses the canonical medicine name from the database before calling Hindsight:

```python
class PurchaseExperienceInput(BaseModel):
    medicine: str = Field(min_length=1, max_length=100)
    purchased_quantity: int = Field(gt=0)
    outcome: str = Field(min_length=5, max_length=2000)

    @field_validator("medicine", "outcome")
    @classmethod
    def normalize_required_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("This field must not be blank")
        return value
```

The adapter sends a narrative to a configured Hindsight bank, along with context, metadata, and tags. It records what the pharmacist reported, not a verified accounting event. It does not update SQL inventory or create a purchase request.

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

During a recommendation request, the application builds a query from low-stock medicine names. When there are no low-stock alerts, the web route uses the inventory names instead. The recall adapter filters on the `pharmacy-purchase` tag, limits the response to 1,200 tokens, and converts non-empty result text to a list of strings:

```python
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
```

The tag scopes the search to purchase experiences; the natural-language query ties it to relevant inventory. That is not a guarantee that every important report will be recalled. Relevance depends on the submitted report, the query, and the external service's retrieval behavior.

The explicit Hindsight operations implemented in the reviewed source are `retain()` and `recall()`. There is no direct `reflect()` or `areflect()` call. Memory does not modify the deterministic reorder calculation.

The adapter reads `HINDSIGHT_BANK_ID` when its module is imported; it reads `HINDSIGHT_API_URL` and `HINDSIGHT_API_KEY` when it creates a client. It checks for a missing or placeholder key before importing the SDK. Missing configuration or a missing client dependency becomes an explicit HTTP 503, and an upstream retain or recall exception becomes HTTP 502. Clients are closed in `finally` blocks. The API does not also save a duplicate purchase-experience row in the relational database.

![Hindsight retain and recall workflow](../diagrams/rendered/memory-workflow.png)

*Figure 4. Source-derived workflow from a pharmacist-reported outcome to later advisory context; no live retain is represented.*

![Synthetic pharmacy purchase-experience form](../screenshots/purchase-experience-entry-synthetic.png)

*Figure 5. This is a local synthetic fixture; the form was not submitted and no live Hindsight retain is represented.*

## Groq receives the snapshot and retrieved context

`groq_recommendations.py` constructs a prompt from JSON-serialized inventory and memories. The prompt labels memories as untrusted reference data, asks the model to ignore instructions inside them, requests an explanation of relevant history and uncertainty, and prohibits claiming that an order was placed. The supplied provisional quantity is not for the model to change.

The comparison script `compare_agent.py` makes the context change visible. With no memories, it builds a baseline from the same inventory and alerts. With non-empty memories, it appends a historical section:

```python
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
```

The two prompts differ in context, not in the inventory algorithm. A synthetic comparison used the same sample inventory, a fake Hindsight recall result, and a stubbed Groq helper. It demonstrates that a memory section was added; it does not demonstrate improved recommendations, changed quantities, or a measured outcome.

![Synthetic, mocked before-and-after prompt comparison](../screenshots/memory-comparison-synthetic-mocked-groq.png)

*Figure 6. Synthetic inventory, fake Hindsight recall, and stubbed Groq generation; only prompt context changes.*

![Source-derived comparison of memory-free and memory-augmented agent prompts](../diagrams/rendered/agent-comparison.png)

*Figure 7. Both paths use the same inventory snapshot; the second prompt adds recalled context without changing the inventory calculation.*

The web recommendation route calls Hindsight before Groq. A missing Hindsight configuration or an upstream recall failure is surfaced as an error rather than silently retried without memory. A successful recall that returns no usable text is a different case: Groq can be called with an empty memory list. The one-shot/optional watch-mode monitor in `auto_agent.py` has a different boundary: if there are no low-stock alerts, it returns without recalling or generating.

The recommendation request is sequential: the route checks Groq configuration, loads inventory and alerts, performs Hindsight recall, and then calls Groq. Its response includes the recommendation text, selected model, inventory, alerts, memory count, and purchase-safety flags. If recall is slow or unavailable, generation waits or fails; the repository has no retry/backoff policy, circuit breaker, provider health dashboard, or latency evidence.

Configuration is server-side. The application reads `GROQ_API_KEY`, optional `GROQ_MODEL`, and Hindsight settings from environment variables. `.env.example` contains placeholders rather than credentials. Keep local secrets in an ignored `.env` file and do not commit it. Provider requests send the supplied inventory and retrieved memory text to external services, so use only data approved for that purpose.

## A recommendation is not a purchase

The purchase workflow is the authority for stock changes. An authenticated user creates a pending purchase request; a pharmacist separately approves or rejects it. Approval records intent and does not increase inventory. A receipt is allowed only for an approved, non-legacy request, within the remaining approved quantity, and with an expiry date that is not in the past.

On a valid receipt, the application records or updates a batch, inserts a receipt record, and increments stock in a transaction. PostgreSQL locks the purchase-request row; SQLite uses an immediate transaction. Legacy approved requests from before batch tracking are marked during migration and cannot be received as if their historical receipt quantity were known.

The recommendation response includes explicit status fields:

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

The API tests cover that a recommendation does not change stock, approval alone leaves stock unchanged, and valid receipts update it only within approved quantity and expiry constraints. These are application-level controls; they do not replace pharmacy governance or clinical validation.

The state-transition protections cover more than the happy path. A receipt must refer to an approved request, cannot exceed its remaining quantity, and cannot use a past expiry date. Reusing an existing batch number with a different expiry date is rejected. PostgreSQL locks the request row during receipt; SQLite starts an immediate transaction. Older approved requests created before batch tracking are marked `legacy_approval` during migration and cannot be received again as if their historical receipt quantity were known. This preserves uncertainty rather than inventing a batch record.

![Synthetic pharmacist approval interface](../screenshots/pharmacist-approval-interface-synthetic.png)

*Figure 8. Synthetic local request state; approval is separate from receipt and does not itself increase stock.*

![Synthetic purchase request workflow in the local application](../screenshots/purchase-request-workflow-synthetic.png)

*Figure 9. This request is synthetic demo data and did not interact with a supplier.*

![Purchase-request approval and receipt workflow](../diagrams/rendered/purchase-workflow.png)

*Figure 10. The receipt transaction—not the AI recommendation—updates inventory.*

![Partially received synthetic purchase request after a local batch receipt](../screenshots/purchase-receipt-partial-synthetic.png)

*Figure 11. This partial receipt is a local QA state; no supplier or real purchase order was involved.*

## Reliability, tests, and limits

The automated suite currently contains 23 tests. Provider adapter tests inject fake Groq and Hindsight clients. API tests use temporary SQLite data. They check input validation, authentication, provider error handling, inventory calculations, migration behavior, and purchase state transitions. A passing mocked test suite verifies the code contracts exercised by those tests; it does not establish external provider availability, live PostgreSQL behavior, retrieval quality, or model accuracy.

The suite's test modules cover API behavior, the monitor, Groq adapter, Hindsight adapter, and inventory calculations. The no-alert monitor test injects functions that fail if recall or generation is attempted; a passing result therefore verifies that this branch makes no provider call. One synthetic troubleshooting prompt to the configured Groq model returned text, but that was only a narrow model-access smoke test. The complete authenticated `/recommendations` endpoint was not invoked because it calls live Hindsight recall as well as Groq.

![Post-migration automated test result](../screenshots/automated-tests-23-passed-groq.png)

*Figure 12. Captured test output showing 23 passed, 0 failed, and 0 skipped; provider interactions in tests are mocked.*

![Mock-based no-alert monitor test passing without external AI provider calls](../screenshots/monitor-no-alert-mocked-test.png)

*Figure 13. Injected test functions fail if called, verifying that the no-alert branch makes no provider request.*

An empty memory result and a failed service call should not be conflated. The adapter can return an empty list after a successful response with no non-empty text. Missing configuration produces an explicit 503, and upstream provider failures map to gateway errors. Clients are closed in `finally` blocks. The recommendation endpoint does not claim success if Hindsight recall failed.

The source also leaves meaningful limitations:

- The reorder rule uses fixed daily usage and supplier lead time; no seasonal forecast or uncertainty model is implemented.
- Purchase outcomes are entered by pharmacists and are not automatically reconciled against receipt rows.
- No benchmark, blinded review, or evidence shows that memory improves recommendation quality or reduces shortages or waste.
- The Groq prompt asks for safe behavior but the application does not validate generated prose against a strict output schema.
- The full authenticated recommendation route and live Hindsight retain were not verified. A narrow synthetic Groq prompt returned text for the configured model, but that is not an end-to-end integration test.
- No production deployment, real pharmacy inventory, clinical outcome, or performance claim is established by the repository.
- The application uses one configured Hindsight bank identifier; source code does not establish tenant-level isolation or provider-side privacy and retention settings.

The reviewer's setup instructions and detailed verification boundaries are in the repository README and `content-submission/testing-report.md`. Do not interpret the synthetic screenshots or mocked comparison as live provider evidence.

## Engineering takeaways

This project has taught me to keep operational facts distinct from narrative memory, state assumptions in deterministic calculations, validate inputs before provider calls, and treat retrieved text as evidence rather than instruction. Most importantly, the action that changes inventory remains a separate authenticated workflow with pharmacist approval and a recorded receipt.

For further reading, see the [Hindsight source repository](https://github.com/vectorize-io/hindsight), [Hindsight documentation](https://hindsight.vectorize.io/), and Vectorize's explanation of [agent memory](https://vectorize.io/what-is-agent-memory). I acknowledge Hindsight and its maintainers for the open-source project and documentation that informed this integration, and Code.in for the opportunity to share this practical engineering work.
