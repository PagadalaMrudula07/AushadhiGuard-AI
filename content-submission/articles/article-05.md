# What Building With Hindsight Taught Me About Agent Reliability

I have learned to treat “memory-aware” as a statement about inputs, not a reliability guarantee. In AushadhiGuard-AI, Hindsight can retain a pharmacist-reported purchasing outcome and retrieve it for a later inventory discussion. That is a useful capability, but every link in the chain can be incomplete: the report may be inaccurate, the query may miss it, the service may be unavailable, or Groq may fail to use it appropriately. Reliability comes from making those conditions visible and keeping the parts of the workflow that affect stock under explicit application control.

The code separates inventory arithmetic from generation. `inventory.py` uses daily usage, supplier lead time, and usable stock to calculate a low-stock flag and a provisional reorder gap. `groq_recommendations.py` receives that snapshot plus a list of recalled memories. Its prompt calls the memories untrusted reference data, asks the model to ignore instructions inside them, and says not to change the provisional quantity or claim to place an order. This is a useful boundary, but it remains prompt guidance; the application does not validate the recommendation against a strict output schema or prove that a model will always follow each instruction.

The comparison in `compare_agent.py` is a good debugging aid because it makes the context delta inspectable. Without Hindsight, `analyze_inventory()` composes a prompt from the demo inventory and low-stock alerts. With non-empty memories, it appends a historical section and instructions to distinguish outcomes from present stock. The script runs both paths only when recall returns memories. That gives me a concrete before-and-after in input construction, but not a controlled evaluation: there is no benchmark dataset, blinded review, accuracy score, or evidence that memory improves the recommendation.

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

I find it helpful to separate an empty result from an unavailable service. `recall_purchase_experiences()` removes blank result text and can return an empty list when the service responded but provided no usable memory. That is not the same as a missing API key or a failed Hindsight request. Missing configuration produces HTTP 503; an exception during retain or recall produces HTTP 502. The client closes in `finally` in either case. In the web recommendation route, a Hindsight error is surfaced; the route does not silently continue with no history. That honest failure can reduce availability, but avoids disguising an upstream outage as an ordinary “no memories found” result.

The test suite makes several of these contracts concrete. `test_hindsight_integration.py` supplies a fake client to inspect the retain payload, recall query, filtered text, and cleanup. It also checks a missing key and a thrown recall exception. `test_groq_recommendations.py` uses a fake model client to confirm that inventory and memory appear in the prompt and the client closes. These are unit-level checks around our own code. They do not verify network authentication, provider response compatibility, rate limits, or service-side retrieval quality.

```python
def test_upstream_recall_failure_is_reported_as_gateway_error(self):
    client = FakeHindsight()
    client.recall = lambda **kwargs: (_ for _ in ()).throw(
        RuntimeError("service unavailable")
    )
    with patch(
        "hindsight_integration.create_client",
        return_value=client,
    ):
        with self.assertRaises(HTTPException) as raised:
            hindsight_integration.recall_purchase_experiences("test")

    self.assertEqual(raised.exception.status_code, 502)
    self.assertTrue(client.closed)
```

The command-line monitor has another useful reliability property: it checks inventory before calling the external AI services. If no item is low, it returns the inventory result without recall or generation. Tests inject functions that fail if called, so they verify that behavior directly. If a cycle fails in one-shot mode, the command returns a nonzero result; in watch mode it reports the error and can wait for the next interval. That is a pragmatic retry-at-the-next-cycle behavior, not a retry policy with backoff or a guarantee of recovery.

The design of `run_agent_cycle()` helps make that test possible: the inventory loader, memory recaller, and recommendation generator are function parameters with production defaults. A test can substitute a tiny inventory snapshot and record the values passed from recall to generation without calling any external provider. This is a lightweight dependency-injection seam rather than a larger agent framework. It gives me a way to verify call ordering and the no-alert branch while keeping the result modest: a passing fake-based test says our orchestration behaves as written, not that remote retrieval is relevant or that model prose is correct.

```python
if not alerts:
    if verbose:
        print("No low-stock medicines detected.")
    return result
```

One subtle reliability boundary is the origin of memory. The web UI asks a pharmacist to enter the outcome after a purchase is known; approval alone is explicitly not treated as a completed purchase. Hindsight stores the submitted narrative and metadata, but the code does not reconcile it with receipt quantities or automatically derive an outcome from SQL rows. A future evaluation should test whether reports are timely, specific, and tied to the correct medicine and event before using them to make broader claims.

I also treat the memory payload as external data. The generation prompt says it is untrusted, which is the right framing for a system that retrieves text created outside the current request. However, the application still sends inventory and retrieved memory text to Groq, and the repository does not establish a provider-side privacy configuration or data-retention policy. The Hindsight adapter uses one configured bank identifier; the source does not show a tenant-level isolation scheme. These are deployment and governance questions, not properties that can be solved by prompt wording alone.

The purchasing workflow provides a stronger kind of reliability than prompt instructions. Purchase requests have explicit statuses. A receipt is allowed only for an approved, non-legacy request and only up to the remaining quantity. The route records a batch and receipt, then increments stock transactionally. Tests verify that approval alone leaves stock unchanged, expired batches are rejected, partial receipts are accounted for, and an over-receipt or expiry mismatch fails. Most importantly, neither the web recommendation route nor the CLI agent places orders. A generated answer can inform a pharmacist, but it does not mutate inventory or trigger procurement.

There are still limits. The reorder rule is a simplified fixed-usage, fixed-lead-time calculation. The checked-in inventory contains four sample medicines. There is no model quality benchmark, full live provider integration test, or evidence of clinical outcomes. A direct synthetic Groq smoke prompt is not a test of the authenticated recommendation workflow. Hindsight retain and recall are implemented, but I found no direct `reflect()` call. I would not claim that memory changes reorder quantities, that AI predicts real demand, or that the system has reduced shortages or waste.

The five lessons I would reuse are: test provider boundaries with fakes but label what those tests cannot prove; distinguish empty data from dependency failure; make external text explicitly untrusted; keep safety-critical state transitions deterministic and transactional; and measure recommendation quality before describing a memory integration as an improvement. A sixth practical lesson is to preserve a no-alert path that does not make unnecessary network calls.

For further reading, I point to the [Hindsight repository](https://github.com/vectorize-io/hindsight), its [documentation](https://hindsight.vectorize.io/), and Vectorize's explanation of [agent memory](https://vectorize.io/what-is-agent-memory). I also want to acknowledge Code.in for the opportunity to share this engineering work and its reliability questions.

![Captured post-migration unittest output showing 23 passed, 0 failed, and 0 skipped](../screenshots/automated-tests-23-passed-groq.png)

*Figure 1. Output from the current Groq-migration test run; provider clients are fakes, not live integrations.*

![Mock-based no-alert monitor test passing without external AI provider calls](../screenshots/monitor-no-alert-mocked-test.png)

*Figure 2. This focused test verifies the no-alert branch with injected functions that fail if called.*

![Synthetic mocked before-and-after prompts captured with a synthetic inventory and fake providers](../screenshots/memory-comparison-synthetic-mocked-groq.png)

*Figure 3. This harness output shows the current prompt difference only; it is not a live service result or quality measurement.*

```mermaid
flowchart LR
    I[Same inventory snapshot] --> B[Memory-free prompt]
    B --> GB[Groq]
    I --> R[Hindsight recall]
    R --> A[Prompt with recalled context]
    I --> A
    A --> GM[Groq]
    GB --> O[Advisory only]
    GM --> O
```

*Figure 4. This source-derived mock comparison illustrates context only, not a reliability or quality improvement.*

My main takeaway is that Hindsight makes an agent's future context richer only when the system can create useful memories, retrieve relevant ones, and handle failures honestly. In this application, that context is advisory. The relational workflow, its validations, and pharmacist decisions remain responsible for actual stock changes. That separation gives me a concrete foundation for reliability work without overstating what memory alone can guarantee.
