# What Hindsight Changed About My Pharmacy Agent's Context

I describe the memory integration in AushadhiGuard-AI as a change in context, not a change in the inventory algorithm. The current stock snapshot answers “what do I know about this medicine now?” A pharmacist-reported purchase outcome can answer “what happened the last time we ordered something similar?” Hindsight gives the application a retain-and-recall path between those two moments. Groq receives the retrieved history alongside current inventory, but the code still calculates low stock and provisional quantity deterministically.

That boundary matters because a recommendation can sound confident even when the evidence is thin. In the baseline prompt inside `compare_agent.py`, I pass the fixed inventory and the low-stock alerts to Groq. The prompt includes the simple formula and asks for a pharmacist review, but it contains no recalled purchase notes. Every generation request is a fresh call; this script does not maintain a conversational transcript. If I run that baseline again, the prompt is built from the same checked-in inventory values unless someone changes the source.

When memory is added, the script does not replace the inventory facts. It appends a section only if `memories` is truthy. The extra instructions ask the model to explain how a historical experience is relevant, not to confuse it with present stock, and not to claim that memory has changed a reorder quantity without a justified calculation.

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

In the script's comparison flow, the sequence is explicit: generate the no-memory baseline, call Hindsight recall, display the retrieved text, and then run the memory-aware analysis only if the result is non-empty. If nothing is returned, the comparison stops instead of pretending there is historical context. That makes the two prompts inspectable, but it is not an experiment with a controlled set of cases, reviewer scores, or measured outcomes. The source does not establish that the second response is more accurate or more useful.

The web adapter makes the memory lifecycle more operational. A pharmacist submits a medicine, a purchased quantity, and an observed outcome through an authenticated endpoint. The app verifies that the medicine exists, then `record_purchase_experience()` sends the note to a configured bank using Hindsight `retain()`. It adds context identifying the reporting pharmacist, metadata for the medicine, quantity, reporter and record type, plus tags for purchase experiences and the normalized medicine name. The relational database keeps inventory and purchasing records; the Hindsight client is responsible for this separate narrative memory.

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

The write is intentionally a report, not a side effect of approving a purchase. The dashboard says to record an outcome after it is known and that approval alone is not evidence that a purchase happened. That distinction reduces one obvious source of noisy memory: an approved request might be cancelled, delivered in parts, or never received. The code still trusts the pharmacist's submitted outcome; it does not independently reconcile the narrative with purchase receipts.

On recall, `hindsight_integration.py` takes a query, asks the same bank for results tagged `pharmacy-purchase`, bounds the request with `max_tokens=1200`, and extracts non-empty result text. The web recommendation route builds a query from low-stock medicine names. When there are no low-stock alerts, it uses all medicine names rather than skipping memory retrieval. `compare_agent.py` uses a fixed, broader query about sample medicines, excess stock, unused units and purchasing mistakes.

That means the recall request is relevant by construction only to the extent that the query and stored report line up. The medicine tag is attached during retain, while recall filters on the broader `pharmacy-purchase` tag and uses natural-language query text to find related results. The web path changes its query with the live alert list; the demonstration uses a fixed set of example terms. The adapter's token limit caps the returned context, but it does not prove that the most important history will always be selected. I would test retrieval with representative reports and queries before relying on it for a high-stakes inventory policy.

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

Once retrieved, memory becomes part of the Groq prompt. `groq_recommendations.py` serializes the inventory and the memory list as JSON, labels the memories as untrusted reference data, asks the model to ignore instructions inside them, and requires it to preserve the supplied provisional quantity. The aim is to let history help explain what deserves a second look without treating a recalled sentence as a command or a source of current stock truth.

This is not a conversational agent that carries a transcript from one browser session to the next. The application asks Hindsight a new query, receives a bounded set of text results, and places those results into one generation request. The `auto_agent.py` path is even more selective: it does not recall anything until its database snapshot produces at least one low-stock alert. In the web route, by contrast, the endpoint still searches using all inventory names when there are no alerts. Those are two actual call-path choices, not a general claim about how Hindsight behaves in every project.

The resulting before-and-after is precise: before memory, the model's context is the present inventory snapshot and the computed alerts; after memory, the request also contains retrieved historical experiences. The data flow changes. `inventory.py` does not. Its `daily_usage * lead_time` rule and non-negative stock gap remain the same. In the live web endpoint, Hindsight is not an optional fallback for that recommendation path: if it is unconfigured or fails, the adapter returns an error. If it is configured and simply returns no usable result text, Groq can be called with an empty list. In either prompt path, the recommendation is advisory: neither model run creates or approves a purchase request, and the code does not automatically purchase medicines.

I do not see a direct `reflect()` or `areflect()` call in the project. The explicit operations are retain and recall. It would be inaccurate to describe this implementation as asking Hindsight to reflect, updating a model from memory, or learning new reorder thresholds automatically. There is also no benchmark in the repository that compares model outputs with and without memory.

I take four lessons from this design. First, distinguish durable narrative context from operational records. Second, keep retrieval queries scoped to a medicine or a pharmacy domain instead of passing an undifferentiated archive. Third, treat retrieved text as evidence that needs interpretation, not as instructions. Fourth, make “no memory found” different from “memory service failed”; those are different states and should be reported differently.

For the Hindsight side of the system, the [source repository](https://github.com/vectorize-io/hindsight), [product documentation](https://hindsight.vectorize.io/), and Vectorize's overview of [agent memory](https://vectorize.io/what-is-agent-memory) are useful context. I also want to acknowledge Code.in for the opportunity to share this practical engineering work.

![Synthetic mocked comparison of the actual memory-free and memory-augmented Groq prompts from compare_agent.py](../screenshots/memory-comparison-synthetic-mocked-groq.png)

*Figure 1. Captured from `compare_agent.py` with fake Hindsight recall and a stubbed Groq generation helper; only recalled context changes.*

```mermaid
flowchart LR
    I[Same inventory snapshot] --> B[Baseline prompt]
    B --> G1[Groq generation]
    I --> M[Hindsight recall]
    M --> A[Augmented prompt]
    I --> A
    A --> G2[Groq generation]
    G1 --> O[Advisory output]
    G2 --> O
    O --> N[No automatic order]
```

*Figure 2. The source-derived comparison shows the added memory context only; it does not claim improved recommendation quality.*

The memory layer is useful because it lets a later request carry a past outcome into a new prompt. That is a concrete change in context. Whether the context improves a particular decision depends on the quality of the reported data, the relevance of retrieval, and careful human review. The code supports that workflow; it does not supply outcome evidence about its effectiveness.
