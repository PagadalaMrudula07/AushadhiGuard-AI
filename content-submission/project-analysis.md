# AushadhiGuard-AI: source-grounded project analysis

## Scope and evidence

This analysis describes the repository revision checked out for the original review. That review found no README; this final review adds a root `README.md` with local setup, test, and provider guidance. No separate project roadmap is present. Findings below are based on the tracked source, SQL schemas, dependency list, tests, and deployment notes. Links point to repository-relative files and line ranges. No API credentials, secret values, runtime results, or performance claims are included.

The project has no explicit roadmap or planned-feature list in the tracked files. Accordingly, “planned” below means only what the deployment notes say to configure or perform; other future ideas are labeled as potential work, not as existing plans.

## 1. Purpose and real-world problem

AushadhiGuard is a pharmacy inventory and purchasing decision-support application. It tracks medicine stock, daily usage, supplier lead time, expiry batches, and purchase requests. A simple demand/lead-time rule highlights stock that may run out before replenishment; a pharmacist can then consider a provisional quantity, request stock, approve or reject the request, and record received batches. The intended operational problem is balancing availability against excess or expired stock. The initial data is a small illustrative set of four medicines, not evidence of a live pharmacy deployment or a measured reduction in shortages or waste. ([`inventory.py:1-42`](../inventory.py#L1-L42), [`database.py:23-35`](../database.py#L23-L35), [`DEPLOYMENT.md:1-8`](../DEPLOYMENT.md#L1-L8))

Groq produces advisory text from the current inventory snapshot and retrieved pharmacist-reported outcomes. Application code explicitly keeps ordering separate: recommendations do not place orders, and purchase requests require a distinct pharmacist workflow. ([`groq_recommendations.py:54-105`](../groq_recommendations.py#L54-L105), [`app.py:1518-1547`](../app.py#L1518-L1547))

## 2. Architecture and technology stack

| Layer | What is present |
|---|---|
| Web UI | A single-page dashboard is embedded as the `DASHBOARD_HTML` string in `app.py`, including its HTML, CSS, and browser JavaScript. It uses `fetch()` against same-origin API routes; no separate frontend package, build pipeline, or static asset tree is tracked. The dashboard includes inventory search/filtering, a light/dark theme saved in browser local storage, authentication, purchase-request actions, purchase-history entry, and AI recommendations. ([`app.py:265-1073`](../app.py#L265-L1073)) |
| HTTP application | FastAPI serves the dashboard and JSON endpoints. Pydantic models validate and normalize medicine, login, request, receipt, and experience input. Startup initializes the selected database through the application lifespan. ([`app.py:34-111`](../app.py#L34-L111), [`app.py:253-263`](../app.py#L253-L263)) |
| Domain logic | `inventory.py` calculates reorder points and low-stock status. `app.py` adds batch-expiry-aware stock calculations and implements request/receipt state transitions. ([`inventory.py:29-74`](../inventory.py#L29-L74), [`app.py:181-250`](../app.py#L181-L250)) |
| Relational storage | SQLite is the local default; setting `DATABASE_URL` selects PostgreSQL through `psycopg`. `schema.sql` and `schema.postgres.sql` define medicines, pharmacists, purchase requests, medicine batches, and purchase receipts with constraints and indexes. Hindsight memories are not stored in these application tables. ([`database.py:59-74`](../database.py#L59-L74), [`schema.sql:1-58`](../schema.sql#L1-L58), [`schema.postgres.sql:1-52`](../schema.postgres.sql#L1-L52)) |
| External AI and memory | The Groq Python SDK calls Groq for recommendation text. `hindsight-client` sends and retrieves purchase experiences from the Hindsight service. The configured model defaults to `openai/gpt-oss-120b`; the key and model are environment-driven. ([`requirements.txt:1-7`](../requirements.txt#L1-L7), [`.env.example:1-5`](../.env.example#L1-L5), [`groq_recommendations.py:8-21`](../groq_recommendations.py#L8-L21), [`hindsight_integration.py:6-30`](../hindsight_integration.py#L6-L30)) |
| Deployment and migration | `DEPLOYMENT.md` describes Vercel hosting with PostgreSQL for durable serverless storage and a one-time SQLite-to-PostgreSQL import. The migration script refuses to populate non-empty destination tables. These are instructions and code paths, not proof of an existing deployed environment. ([`DEPLOYMENT.md:1-34`](../DEPLOYMENT.md#L1-L34), [`migrate_sqlite_to_postgres.py:77-143`](../migrate_sqlite_to_postgres.py#L77-L143)) |

The dependency list also includes `python-dotenv`, `fastapi`, `uvicorn[standard]`, `httpx`, and `psycopg[binary]`. It uses open-ended minimum versions rather than a lockfile; no Python runtime version or frontend toolchain is pinned in the tracked repository. ([`requirements.txt:1-7`](../requirements.txt#L1-L7))

### Main request paths

1. **Inventory view:** the dashboard requests `/inventory`; the API loads medicine and batch rows, calculates usable stock and reorder fields, and returns JSON. `/inventory/alerts` returns the low-stock subset. Both routes are read-only and do not require pharmacist authentication. ([`app.py:1499-1516`](../app.py#L1499-L1516))
2. **Purchase control:** an authenticated pharmacist creates a pending request, approves or rejects it, then records one or more receipts against an approved request. Approval alone does not increase stock. A receipt creates or updates a batch, records a receipt row, and increments medicine stock in the same transaction. ([`app.py:1186-1240`](../app.py#L1186-L1240), [`app.py:1303-1455`](../app.py#L1303-L1455))
3. **Memory-aware recommendation:** an authenticated caller checks Groq configuration, reads inventory, recalls Hindsight entries related to low-stock medicines (or all medicines if none are low), and passes both sets of evidence to Groq. The response includes the recommendation and explicitly reports that approval is required and no order was placed. ([`app.py:1518-1547`](../app.py#L1518-L1547))

## 3. Hindsight integration: what actually runs

`hindsight_integration.py` is the production-facing adapter. It reads a configurable bank ID, API URL, and API key, constructs the `Hindsight` client, and reports missing configuration as HTTP 503. It translates save/retrieval failures to HTTP 502 and closes the client in `finally` blocks. ([`hindsight_integration.py:6-30`](../hindsight_integration.py#L6-L30), [`hindsight_integration.py:34-91`](../hindsight_integration.py#L34-L91))

### Retain

The authenticated `POST /purchase-experiences` endpoint validates the medicine against the relational inventory, then calls `record_purchase_experience`. The adapter calls the synchronous `client.retain()` method with a pharmacist-reported narrative, context, metadata (`medicine`, quantity, reporter, record type), and pharmacy-purchase/medicine tags. The UI copy says to record an outcome after it is known and clarifies that approval alone is not a completed purchase. ([`app.py:1242-1269`](../app.py#L1242-L1269), [`app.py:637-639`](../app.py#L637-L639), [`hindsight_integration.py:34-68`](../hindsight_integration.py#L34-L68))

Representative production call:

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
([`hindsight_integration.py:42-60`](../hindsight_integration.py#L42-L60))

There are also standalone examples: `learn.py` interactively validates three fields and uses asynchronous `client.aretain()`, while `memory.py` is a synchronous sample that retains a hard-coded illustrative experience and then recalls it. These are separate scripts, not the web application's primary integration path. ([`learn.py:8-54`](../learn.py#L8-L54), [`memory.py:1-32`](../memory.py#L1-L32))

### Recall

The adapter calls synchronous `client.recall()` against the same bank, scoped to the `pharmacy-purchase` tag, with `max_tokens=1200`; it extracts non-empty result text. The authenticated `GET /purchase-experiences` endpoint builds a medicine-specific or general query. The `/recommendations` endpoint constructs a query from current low-stock medicine names and sends the recalled text to Groq. ([`hindsight_integration.py:70-91`](../hindsight_integration.py#L70-L91), [`app.py:1271-1300`](../app.py#L1271-L1300), [`app.py:1518-1547`](../app.py#L1518-L1547))

An independent command-line monitor in `auto_agent.py` loads database inventory, and only when it finds low-stock alerts does it recall relevant experiences and request a Groq recommendation. `--watch` repeats that cycle at an interval; it still does not place orders. ([`auto_agent.py:41-109`](../auto_agent.py#L41-L109), [`auto_agent.py:110-144`](../auto_agent.py#L110-L144))

### Reflect

No direct Hindsight `reflect()`/`areflect()` operation is implemented in the tracked repository. The observed integration consists of retain and recall calls; it would be inaccurate to describe project code as invoking Hindsight reflection. Any reflection performed internally by the external Hindsight service is outside the evidence in this repository.

### Configuration and failure behavior

Hindsight is an external, config-dependent feature. Deployment documentation calls its key optional for the application generally, but routes that actually record or recall experiences require it: the adapter returns 503 when configuration is absent and 502 when the upstream operation fails. Those paths do not silently substitute an empty memory result on Hindsight errors. Inventory CRUD and purchase approval do not call Hindsight. The example environment file contains variable names/placeholders only; credentials belong in environment configuration, not source control. ([`hindsight_integration.py:9-26`](../hindsight_integration.py#L9-L26), [`hindsight_integration.py:61-91`](../hindsight_integration.py#L61-L91), [`DEPLOYMENT.md:24-34`](../DEPLOYMENT.md#L24-L34), [`.env.example:1-8`](../.env.example#L1-L8))

## 4. Agent behavior before and after memory integration

`compare_agent.py` contains the clearest in-repository comparison. Its `analyze_inventory(memories=None)` builds a baseline prompt from the fixed demo inventory and low-stock alerts. When non-empty memories are supplied, it appends a historical-memory section and asks Groq to explain their influence while distinguishing history from current stock. The script prints a “without Hindsight” analysis, recalls memory, and performs a second analysis only if results were returned. This is a demonstration path, not a controlled evaluation: it does not record outputs against a benchmark, score recommendations, or prove that adding memory improves accuracy. ([`compare_agent.py:25-84`](../compare_agent.py#L25-L84), [`compare_agent.py:88-128`](../compare_agent.py#L88-L128))

In the current web path, the recommendation endpoint always attempts recall after Groq configuration and inventory loading, then includes the returned memories in the generation request. `groq_recommendations.py` frames memories as untrusted reference data and instructs the model not to invent facts, provide medical advice, or change the supplied provisional quantity. The recommendation is decision-support text; the deterministic quantity remains computed from inventory and is not altered by a memory-learning algorithm. ([`app.py:1518-1547`](../app.py#L1518-L1547), [`groq_recommendations.py:23-50`](../groq_recommendations.py#L23-L50))

There are two distinct memory failure/no-memory cases:

- If Hindsight is configured but returns no result text, Groq can still receive an empty memory list; the adapter filters blank results. The recommendation endpoint still reports the count of recalled items. ([`hindsight_integration.py:73-84`](../hindsight_integration.py#L73-L84), [`app.py:1532-1547`](../app.py#L1532-L1547))
- If Hindsight is unconfigured or unavailable, the web recall path returns an error rather than falling back to a memory-free recommendation. The standalone comparison script has an explicit “no memories” stop condition, while the CLI monitor reports the failed cycle. ([`hindsight_integration.py:9-17`](../hindsight_integration.py#L9-L17), [`compare_agent.py:110-128`](../compare_agent.py#L110-L128), [`auto_agent.py:120-144`](../auto_agent.py#L120-L144))

No code establishes a historical pre-integration production agent or measured “before versus after” outcomes. The supported comparison is prompt construction with no memory context versus prompt construction with recalled context.

## 5. Implemented, configurable, documented, and planned

| Status | Evidence-based description |
|---|---|
| **Implemented** | Dashboard, health/auth endpoints, medicine inventory reads and authenticated CRUD, low-stock alerts, pharmacist purchase request/approve/reject workflow, batch-based receipt/expiry tracking, purchase experience capture and recall, Groq recommendation endpoint, SQLite/PostgreSQL adapters, and SQLite-to-PostgreSQL import utility. ([`app.py:1074-1132`](../app.py#L1074-L1132), [`app.py:1186-1455`](../app.py#L1186-L1455), [`app.py:1499-1767`](../app.py#L1499-L1767), [`migrate_sqlite_to_postgres.py:77-143`](../migrate_sqlite_to_postgres.py#L77-L143)) |
| **Config-dependent** | PostgreSQL, Groq generation, and Hindsight storage/retrieval require their environment configuration. The deployment guide describes Vercel setup and migration, but no deployment status is established by the code. ([`database.py:59-74`](../database.py#L59-L74), [`groq_recommendations.py:15-21`](../groq_recommendations.py#L15-L21), [`hindsight_integration.py:9-30`](../hindsight_integration.py#L9-L30), [`DEPLOYMENT.md:9-34`](../DEPLOYMENT.md#L9-L34)) |
| **Documented** | Vercel deployment, external PostgreSQL provisioning, environment-variable setup, and optional migration of existing SQLite rows are described in `DEPLOYMENT.md`. These instructions do not demonstrate that a live Vercel project or provider database exists. ([`DEPLOYMENT.md:1-34`](../DEPLOYMENT.md#L1-L34)) |
| **Planned** | No tracked roadmap, TODO list, or explicit unimplemented feature plan was found. Do not treat potential enhancements listed later as committed project plans. |

## 6. Notable engineering decisions and real code

### Deterministic reorder rule, separate from generative AI

The core arithmetic is a fixed lead-time rule: reorder point is daily usage multiplied by supplier lead time; low stock is based on usable stock, and the provisional quantity is the non-negative difference. It is not a learned forecast.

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
([`inventory.py:29-42`](../inventory.py#L29-L42))

### Expiry-aware stock and legacy compatibility

`inventory_record()` totals batch stock, expired stock, stock expiring within 30 days, and untracked stock. It subtracts expired batch quantity when calculating usable stock, while preserving the separately stored on-hand stock. Purchase requests also carry a `legacy_approval` flag: earlier approved requests are identified so they cannot be received again as if they were new, tracked receipts. The SQLite initializer and PostgreSQL initializer both contain compatibility handling, and tests cover legacy behavior. ([`app.py:181-250`](../app.py#L181-L250), [`database.py:88-113`](../database.py#L88-L113), [`database.py:202-222`](../database.py#L202-L222), [`test_api.py:317-365`](../test_api.py#L317-L365))

### Transactional receipt rather than approval-driven stock changes

Receipt processing begins a write transaction (`BEGIN IMMEDIATE` for SQLite; PostgreSQL additionally locks the request row), checks approval state and remaining quantity, rejects expired or conflicting batch data through validation/constraints, then writes the receipt and increments stock before committing. The tests verify that approval alone does not change stock and that partial, excessive, expired, and legacy receipts are handled. ([`app.py:1346-1455`](../app.py#L1346-L1455), [`app.py:70-111`](../app.py#L70-L111), [`test_api.py:100-196`](../test_api.py#L100-L196))

### Advisory generation and prompt boundary

The Groq prompt serializes the supplied snapshot and memories, explicitly treats memory as data rather than instructions, and tells the model not to change the supplied provisional quantity or claim to place an order. This is a prompt-level safeguard, not a guarantee of model behavior; the separate authenticated purchase workflow remains the actual state-changing mechanism. ([`groq_recommendations.py:23-50`](../groq_recommendations.py#L23-L50), [`app.py:1518-1547`](../app.py#L1518-L1547))

### Database portability and migration

The `PostgresConnection` adapter translates SQLite-style `?` placeholders and `BEGIN IMMEDIATE` to PostgreSQL equivalents. The migration utility converts date/timestamp fields, copies the five relational tables, rejects non-empty destinations, and resets identity sequences. This reduces application query divergence but is not a substitute for testing against a live PostgreSQL server. ([`database.py:36-74`](../database.py#L36-L74), [`migrate_sqlite_to_postgres.py:19-35`](../migrate_sqlite_to_postgres.py#L19-L35), [`migrate_sqlite_to_postgres.py:77-143`](../migrate_sqlite_to_postgres.py#L77-L143))

## 7. Current limitations and technical challenges

- **Simplified planning model:** the rule uses fixed daily usage and lead time. There is no evidence of demand seasonality, uncertainty buffers, supplier variability, price/availability feeds, or a statistical forecasting model. Results should be read as a basic review aid, not a validated ordering plan. ([`inventory.py:29-42`](../inventory.py#L29-L42))
- **Small seeded sample:** the default inventory is four hard-coded medicines. Real-world adoption depends on users entering and maintaining accurate inventory, usage, lead-time, batch, and outcome data. ([`database.py:23-35`](../database.py#L23-L35))
- **Human-entered memory, no automatic reconciliation:** Hindsight receives an outcome only when an authenticated pharmacist submits it. The application does not automatically verify that a reported quantity matches a purchase request or receipt, nor does it automatically learn from every completed request. The Hindsight store is external to the relational schema. ([`app.py:1242-1269`](../app.py#L1242-L1269), [`schema.sql:1-58`](../schema.sql#L1-L58))
- **Memory does not alter deterministic math:** retrieved experiences are context for generated explanations/review; no code updates usage rates, reorder points, or quantities from Hindsight. There is no direct reflect call and no evidence of a measured benefit from memory. ([`groq_recommendations.py:23-50`](../groq_recommendations.py#L23-L50), [`inventory.py:29-42`](../inventory.py#L29-L42))
- **External service dependency on AI workflows:** generation requires Groq configuration; purchase-history and recommendation calls also require Hindsight. Upstream failures surface as errors, and the main web recommendation route has no memory-free fallback. API latency, quotas, privacy controls, and provider availability are not tested here. ([`groq_recommendations.py:15-21`](../groq_recommendations.py#L15-L21), [`hindsight_integration.py:61-91`](../hindsight_integration.py#L61-L91))
- **Single configured memory bank:** bank identity defaults from one application-level environment value; no organization/tenant-specific memory-bank routing or access-control model appears in the integration. A multi-pharmacy deployment would need an explicit data-isolation design. ([`hindsight_integration.py:6-7`](../hindsight_integration.py#L6-L7), [`hindsight_integration.py:42-77`](../hindsight_integration.py#L42-L77))
- **Operational/security hardening remains important:** pharmacist passwords are salted and PBKDF2-hashed, and session cookies are HTTP-only and SameSite strict. However, the local SQLite bootstrap permits a default password when no password variable is supplied, and the session signer has a development fallback; PostgreSQL startup rejects a missing session-secret variable. Production operators must set strong private values and protect database/provider credentials. This analysis intentionally does not repeat those fallback strings or any credential values. ([`database.py:295-313`](../database.py#L295-L313), [`app.py:114-179`](../app.py#L114-L179), [`DEPLOYMENT.md:24-34`](../DEPLOYMENT.md#L24-L34))
- **Monolithic web presentation:** the UI is embedded in `app.py`, so frontend assets, API routes, and backend concerns are not separated into independently built/tested packages. The repository has no pinned dependency lockfile or visible CI configuration. ([`app.py:265-1073`](../app.py#L265-L1073), [`requirements.txt:1-7`](../requirements.txt#L1-L7))
- **Version and integration uncertainty:** dependency requirements specify lower bounds, while there is no checked-in lockfile. Existing tests mock Groq and Hindsight and exercise SQLite; the repository contains no evidence of live-provider or live-PostgreSQL integration-test results. ([`requirements.txt:1-7`](../requirements.txt#L1-L7), [`test_hindsight_integration.py:11-69`](../test_hindsight_integration.py#L11-L69), [`test_groq_recommendations.py:10-49`](../test_groq_recommendations.py#L10-L49), [`test_api.py:300-315`](../test_api.py#L300-L315))

## 8. Tests and evidence coverage

Five `unittest` modules are tracked: inventory calculations, API/database behavior, auto-agent flow, Groq prompt/generation behavior, and Hindsight integration. The API tests cover health/dashboard response, sample inventory, request approval and bounded receipts, schema compatibility, authentication, Hindsight-backed experience endpoints, and recommendation responses. The Hindsight/Groq tests use fakes or mocks, so they check application call shapes and error handling rather than service behavior. The auto-agent tests verify that no external AI calls occur when there are no low-stock alerts. ([`test_inventory.py:1-28`](../test_inventory.py#L1-L28), [`test_api.py:33-480`](../test_api.py#L33-L480), [`test_auto_agent.py:7-72`](../test_auto_agent.py#L7-L72), [`test_groq_recommendations.py:10-49`](../test_groq_recommendations.py#L10-L49), [`test_hindsight_integration.py:11-69`](../test_hindsight_integration.py#L11-L69))

This analysis was updated after the Groq provider migration and the current checkout's automated suite was rerun: 23 tests passed, with no failures or skips. A later troubleshooting smoke check confirmed one synthetic prompt returned non-empty text from the configured Groq model; the full recommendation route, persistent Hindsight retain, database migration, and deployment were not tested.

## 9. Potential technical article angles

1. **From stock counts to reviewable replenishment:** explain the transparent lead-time formula, its limits, expiry-aware usable stock, and why the quantity remains provisional.
2. **Memory as evidence, not authority:** trace how a human-reported outcome is retained, tagged, recalled, and inserted into a guarded prompt; emphasize that no reflection call or automatic numerical learning is present.
3. **Human approval as the boundary around AI:** show how recommendation generation is read-only while requests, decisions, and batch receipts form separate state transitions.
4. **Supporting local SQLite and serverless PostgreSQL:** discuss the adapter, schema compatibility, non-empty-destination guard, and practical integration tests still needed.
5. **How to evaluate memory-aware recommendations rigorously:** use the repository's with/without-memory demo as a starting point, then propose a repeatable dataset, blinded review, factuality checks, and outcome metrics. No improvement or benchmark should be claimed until measured.

