# Testing and Integration Report

## Scope and safety

After the Gemini-to-Groq provider migration, the complete automated suite was rerun with `python -m unittest discover -v`: **23 passed, 0 failed, 0 skipped**. API tests use temporary SQLite data, and purchase requests and receipts exist only in those test fixtures. Groq and Hindsight calls in the suite are mocked. During later troubleshooting, one direct synthetic prompt to Groq confirmed that `openai/gpt-oss-120b` returned non-empty text; this was a narrow model-access smoke check, not an end-to-end recommendation test. No credential values were printed. No live Hindsight retain, production inventory operation, or real purchase request was performed. The earlier Gemini live comparison predates this migration and is not evidence of Groq behavior.

The final local smoke check started the app on `127.0.0.1:8001` with a fresh SQLite file outside the repository. `GET /`, `GET /inventory`, and `GET /inventory/alerts` all returned HTTP 200; the inventory endpoint showed the four checked-in sample medicines. No purchase, receipt, or recommendation route was called. The local `.env` contains configured Groq and Hindsight keys; values were not displayed.

## Automated test results

| Test module | Passed | Failed | Skipped |
|---|---:|---:|---:|
| `test_api.py` | 11 | 0 | 0 |
| `test_auto_agent.py` | 3 | 0 | 0 |
| `test_groq_recommendations.py` | 4 | 0 | 0 |
| `test_hindsight_integration.py` | 3 | 0 | 0 |
| `test_inventory.py` | 2 | 0 | 0 |
| **Total** | **23** | **0** | **0** |

The tests cover request validation and authorization, SQLite schemas and legacy migration, inventory thresholds, mocked Hindsight retain/recall and upstream errors, Groq prompt boundaries and response handling, and the opt-in monitor path. The provider tests inject fakes; they establish adapter behavior, not provider availability or production correctness. The PostgreSQL adapter test checks SQL translation and locking behavior without connecting to a PostgreSQL server.

The API tests specifically verify that a recommendation request does not change stock, and that stock changes only after an approved request receives bounded, expiry-validated batches. Test purchase records are synthetic and confined to the temporary database.

## Provider integration status

| Capability | Result | Evidence and limits |
|---|---|---|
| Hindsight `retain()` | Mocked path passed; live write not attempted | `test_records_and_recalls_pharmacist_reported_history` exercises the adapter with a fake client. No real memory was written because a live retain is persistent. |
| Hindsight `recall()` | Mocked path passed; a historical read-only live recall had succeeded before migration | That earlier check returned four items; it was not repeated for this provider change. Memory text and pharmacist details are intentionally omitted. A successful recall does not establish that the full application workflow is production-ready. |
| Groq generation | Mocked tests passed; one direct synthetic prompt returned non-empty text | The user's configured key can access `openai/gpt-oss-120b`. This does not verify the app's complete recommendation route, output quality, or reliability. The earlier Gemini comparison is not Groq evidence. |
| Full live recommendation endpoint | Not verified in this run | The endpoint requires pharmacist authentication and both external providers. Its deterministic behavior and advisory response contract are covered by isolated tests, not by a live API request. |
| Live PostgreSQL | Not verified | The suite tests the adapter's SQL translation but does not establish a connection to a PostgreSQL server. |

### Hindsight operation details

`hindsight_integration.py` calls `client.retain()` only from `record_purchase_experience()`, with pharmacist-reported content and purchase tags. The authenticated `POST /purchase-experiences` route validates the request and confirms the medicine exists before calling that adapter. It does not insert a second experience record into the relational database.

`recall_purchase_experiences()` calls `client.recall()` with the pharmacy-purchase tag and a 1,200-token cap, then returns nonblank result text. The recommendation endpoint and the purchase-experience read endpoint use this helper. Missing Hindsight configuration or client dependency produces an explicit 503; an upstream retain or recall failure maps to 502. Clients are closed in `finally` blocks.

There is no direct `reflect()` call in the reviewed source. Do not describe the application as executing a separate reflect operation.

### Groq and recommendation boundaries

`groq_recommendations.py` uses `GROQ_API_KEY` and `GROQ_MODEL`, then sends a chat-completions request through the Groq SDK. Its advisory prompt uses the inventory snapshot and memories, marks memory as untrusted reference data, tells the model not to change the provisional quantity, and prohibits claiming that an order was placed. The `/recommendations` response includes `approval_required: true` and `orders_placed: false`. These are implemented prompt and API safeguards, not a guarantee about all possible model text.

The deterministic reorder point and provisional quantity come from `inventory.py`: daily usage multiplied by supplier lead time, then the nonnegative difference between reorder point and usable stock. Hindsight supplies historical context; it does not perform that calculation.

## Synthetic before-and-after comparison

`compare_agent.py` was exercised after the migration in a fresh Python process with a one-item synthetic inventory, a fake Hindsight client, and a stubbed Groq generation helper injected before import. The harness captured prompts in memory and asserted that:

- Both calls used the same `SyntheticTablet` inventory snapshot.
- The baseline prompt contained no `RELEVANT HINDSIGHT MEMORIES` section.
- The second prompt included one synthetic recall: “a 10-unit purchase left 6 units unused.”
- Two stubbed generations ran, one fake recall ran, and the fake Hindsight client was closed.
- No HTTP purchase route, database write, live provider, or real pharmacist memory was used.

The synthetic record uses stock 2, daily usage 3, and lead time 2, giving the unchanged illustrative reorder point 6 and provisional quantity 4 under the code's formula. The exercise verifies a context difference, not a better recommendation, changed quantity, or measured outcome. The script's direct top-level execution uses real provider clients and prints returned memories; do not run it against a real bank for a screenshot.

## Source evidence

- `hindsight_integration.py`: `BANK_ID`, client configuration, `record_purchase_experience()`, and `recall_purchase_experiences()`.
- `app.py`: request models near lines 70-105; `/purchase-experiences` near lines 1242-1301; purchase approval and receipt handlers near lines 1303-1454; `/recommendations` near lines 1518-1547.
- `groq_recommendations.py`: Groq configuration, prompt boundary, chat-completions response extraction, error mapping, and client cleanup.
- `inventory.py`: deterministic inventory calculation and validation near lines 29-76.
- `compare_agent.py`: baseline prompt, recall, and conditional augmented prompt.
- `auto_agent.py`: alert-gated recall/generation and explicit `orders_placed: False`.
- `test_api.py`: temporary API database, recommendation stock invariant, and receipt bounds/expiry checks.
- `test_hindsight_integration.py`, `test_groq_recommendations.py`, `test_auto_agent.py`, and `test_inventory.py`: focused mocked and deterministic behavior tests.

## Remaining verification limits

The direct smoke check establishes only that one synthetic prompt returned text from the selected Groq model. It does not establish behavior of the complete authenticated recommendation endpoint, Hindsight retain, PostgreSQL connectivity, deployed service behavior, clinical outcomes, or model accuracy. A live retain would create persistent memory and was deliberately excluded. No performance measurements or recommendation-quality claims are made.
