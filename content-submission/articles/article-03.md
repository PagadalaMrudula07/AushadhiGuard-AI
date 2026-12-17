# How I Connected Hindsight to a FastAPI Backend

The most useful decision in this integration was to make Hindsight an ordinary backend dependency with a small adapter, rather than scattering client construction and error handling across route handlers. In AushadhiGuard-AI, `app.py` owns HTTP concerns, `hindsight_integration.py` owns Hindsight calls, and `groq_recommendations.py` owns Groq prompt construction and generation. That division gives me clear places to validate inputs, manage provider credentials, normalize results, and explain failures to a caller.

The application is a FastAPI service. It serves an embedded HTML dashboard at `/`, exposes inventory and purchase routes, and uses Pydantic models at request boundaries. The Hindsight-facing HTTP surface has two routes: authenticated `POST /purchase-experiences` records a pharmacist's observed outcome; authenticated `GET /purchase-experiences` recalls either medicine-specific or general history. The `POST /recommendations` route then coordinates inventory, Hindsight, and Groq. All provider access happens server-side, so the browser sends business input rather than a provider key.

I validate the record before calling the external service. For a purchase experience, the medicine name must be non-empty and bounded, the quantity must be positive, and the outcome must have a meaningful minimum length and a maximum size. The endpoint then checks the relational database for a medicine with that name, using a case-insensitive lookup, and returns a not-found response if the entry does not exist. Only after this check does it call the Hindsight adapter.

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

In the route, I normalize the name to the canonical spelling already stored in the database, close the relational connection, and then call `record_purchase_experience()`. This keeps the Hindsight helper focused on provider work. On success, the route returns a `201 Created` response with a simple recorded status; it does not add a second copy of the memory to the application's SQL schema. The separate Hindsight store is the destination for narrative history.

The adapter reads configuration from environment variables at two points. `HINDSIGHT_BANK_ID` is copied into the module-level `BANK_ID` when `hindsight_integration.py` is imported; `HINDSIGHT_API_URL` and `HINDSIGHT_API_KEY` are read when `create_client()` constructs a client. The key is checked before the package is imported. A missing or placeholder key becomes HTTP 503; an unavailable client dependency also becomes an explicit 503. The adapter creates a fresh client per operation and closes it in a `finally` block, so a failed provider call does not skip cleanup.

```python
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
```

The actual retain call stores a pharmacist-reported statement about the medicine, quantity, and outcome. It also supplies context, structured metadata, and tags for pharmacy purchases and the medicine name. The retrieve helper applies the `pharmacy-purchase` tag, limits the returned context to 1,200 tokens, and converts the SDK response into a plain list of non-empty strings. That normalization means the rest of the application does not need to understand the response object's structure.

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

Errors are part of the API contract. The adapter turns upstream exceptions into HTTP 502 responses with operation-specific messages, and the client's cleanup runs in `finally`. The web recommendation route does not hide a recall failure by calling Groq without memory. That is a deliberate current behavior: the route depends on both services. Other inventory operations do not require Hindsight, and a configured Hindsight request that returns no non-empty results is different from a failed request; the former produces an empty memory list.

The recommendation path invokes the providers sequentially: Hindsight recall completes before Groq generation begins. That makes the route's result depend on both service boundaries, and a slow or unavailable recall can delay or prevent the generation call. I found no latency measurements, retry/backoff policy, circuit breaker, or provider health dashboard in the repository, so I would not characterize this path as optimized or highly available. The response includes a memory count, which is useful context for a caller but is not a trace of retrieval relevance.

The coordination route demonstrates the before-and-after context within one service. `GET /inventory` exposes the current inventory calculation with no Hindsight context. `POST /recommendations` first checks Groq configuration, loads inventory, forms a query from low-stock medicine names (or all medicine names when there are no alerts), calls recall, and passes both lists to Groq. Its response contains the recommendation, model name, inventory, alerts, memory count, and explicit `approval_required` and `orders_placed` flags. This is a code-level comparison of inputs, not evidence that memory changes quantities or improves the result. The endpoint does not create, approve, or send a purchase order; that remains a separate authenticated pharmacist workflow.

The Groq helper keeps its own provider boundary. It reads `GROQ_MODEL` with a default, creates the Groq client, sends a chat-completions request, extracts the first choice's message content, rejects empty output, converts request failures to HTTP 502, and closes the client if it has a close method. The recommendation helper builds a prompt from JSON-serialized inventory and memories. That prompt calls memory untrusted reference data and says to ignore instructions inside it. The model is asked to discuss a historical outcome but not to change the supplied provisional quantity or make a medical recommendation.

```python
response = client.chat.completions.create(
    model=selected_model,
    messages=[{"role": "user", "content": prompt}],
)
choices = getattr(response, "choices", None)
message = getattr(choices[0], "message", None) if choices else None
recommendation = getattr(message, "content", None)
```

I also keep configuration behavior explicit in the deployment notes: Groq and Hindsight credentials are environment settings, not source constants. The implementation uses empty values in `.env.example` rather than real keys. In a deployment, operators need to confirm the service URL, key, and bank configuration; a successful import of the Python client alone does not prove that the configured service is reachable.

The before-and-after comparison in `compare_agent.py` is useful when explaining why this route exists. Its no-memory call builds a prompt from current inventory and alerts. Its second call appends recalled history and asks Groq to discuss relevance. The FastAPI route follows the same context pattern but ties it to a live, validated inventory snapshot and authenticated API workflow. Neither path invokes `reflect()` directly, and neither modifies the arithmetic reorder calculation.

The tests focus on contracts that can be verified without live credentials. `test_hindsight_integration.py` injects a fake client to check that retain fields are passed, recall text is normalized, the client closes, missing configuration returns 503, and a recall exception becomes 502. Groq tests use a fake generation client to check supplied evidence, prompt safeguards, and cleanup. API tests mock provider calls to verify authentication and that recommendation generation does not alter stock. These tests are valuable, but they do not prove external service compatibility or live PostgreSQL behavior.

My reusable backend lessons are straightforward: validate domain input before network work; centralize SDK lifecycle and error translation; keep external credentials on the server; and write tests against provider contracts while being honest about what mocks cannot establish. I would also instrument latency and error rates before treating an external memory call as operationally reliable.

For readers who want the dependency's own context, I recommend the [Hindsight GitHub repository](https://github.com/vectorize-io/hindsight), the [Hindsight documentation](https://hindsight.vectorize.io/), and Vectorize's primer on [agent memory](https://vectorize.io/what-is-agent-memory). I also want to acknowledge Code.in for the opportunity to share this backend engineering work.

![Authenticated local purchase-experience form with synthetic fixture text that was not submitted](../screenshots/purchase-experience-entry-synthetic.png)

*Figure 1. The UI shows the entry fields only; this screenshot does not demonstrate a live API submission or Hindsight retain.*

```mermaid
flowchart TD
    P[Authenticated pharmacist] --> V[Validate experience input]
    V --> R[Hindsight retain]
    P --> Q[Recommendation request]
    Q --> C[Hindsight recall]
    C --> G[Groq chat completion]
    G --> A[Advisory response]
```

*Figure 2. This source-derived flow does not imply a live retain or a live recommendation request.*

The adapter is small, but its boundaries matter. It prevents route handlers from carrying SDK-specific details, makes missing configuration visible, and lets the application pass retrieved history into generation in a predictable shape. It does not remove the need to monitor provider behavior, review prompt output, or keep the pharmacist in control of purchasing.
