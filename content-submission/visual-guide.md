# Visual Assets and Capture Notes

## Evidence and safety boundaries

Application screenshots were captured from the local AushadhiGuard interface using a disposable SQLite database seeded with synthetic medicine and batch data. The local browser automation used Chrome DevTools Protocol because Playwright was unavailable. No production inventory, live Hindsight retain, full live recommendation endpoint, or supplier interaction was used. Synthetic purchase-request and receipt states exist only in the temporary local database used for these captures.

The purchase-experience form screenshot contains an explicitly synthetic fixture and was not submitted. `ai-recommendation-interface-provider-disabled.png` is a historical Gemini-era screenshot and is not the current Groq interface; do not publish it as current UI evidence. The older `memory-comparison-synthetic-mocked.png` also names Gemini in its banner and should not be published after the provider switch. The replacement comparison graphic is rendered from actual `compare_agent.py` prompts using synthetic data, fake Hindsight recall, and a stubbed Groq generation helper. `automated-tests-23-passed-groq.png` was rendered from the actual post-migration unittest output; provider tests still use fakes, not live integrations.

`compare_agent.py` invokes provider calls during direct execution. Do not run it directly for screenshots or display actual returned memory text.

## Captured application screenshots

All paths below are relative to `content-submission/` and are in `screenshots/`.

| Asset | What it shows | Evidence note |
|---|---|---|
| `dashboard-synthetic.png` | Main dashboard and synthetic inventory summary | Disposable local database |
| `medicine-inventory-synthetic.png` | Inventory rows and stock fields | Synthetic medicines |
| `low-stock-alerts-synthetic.png` | Low-stock view | Synthetic quantities |
| `purchase-experience-entry-synthetic.png` | Purchase experience entry form | Fixture not submitted; no retain |
| `purchase-request-workflow-synthetic.png` | Purchase request workflow | Local synthetic request only |
| `pharmacist-approval-interface-synthetic.png` | Pharmacist approval controls and request state | Local synthetic request; no external purchase |
| `purchase-receipt-partial-synthetic.png` | Partially received request | Local synthetic receipt only |
| `expiry-aware-inventory-synthetic.png` | Expired, expiring, and untracked batch quantities | Synthetic batch dates |
| `ai-recommendation-interface-provider-disabled.png` | Historical Gemini-era recommendation panel | Legacy screenshot; do not present as current Groq UI |
| `automated-tests-22-passed.png` | Pre-migration test output | Superseded; lists Gemini-era test names |
| `automated-tests-22-passed-groq.png` | Intermediate post-migration test output | Superseded by the 23-test capture after Groq error coverage was added |
| `automated-tests-23-passed-groq.png` | Current post-migration unittest output | 23 passed, 0 failed, 0 skipped; Groq/Hindsight clients mocked |
| `monitor-no-alert-mocked-test.png` | Focused no-alert monitor test | Mocked test; asserts no external calls |
| `memory-comparison-synthetic-mocked.png` | Older side-by-side baseline and augmented prompts | Synthetic/mock, but banner names the former provider; do not publish after migration |
| `memory-comparison-synthetic-mocked-groq.png` | Current `compare_agent.py` prompt pair | Synthetic inventory, fake Hindsight recall, stubbed Groq helper; context-only |

## Rendered diagrams

The four checked-in Mermaid sources are the current source of truth. The architecture, memory-workflow, and agent-comparison sources name Groq; all four SVGs parse as XML. The three provider-specific PNGs were refreshed from their current SVGs with local Microsoft Edge rendering and cropped to the diagram content. The purchase-workflow SVG/PNG remains provider-neutral:

- `architecture.mmd` → `rendered/architecture.svg` and `rendered/architecture.png`
- `memory-workflow.mmd` → `rendered/memory-workflow.svg` and `rendered/memory-workflow.png`
- `agent-comparison.mmd` → `rendered/agent-comparison.svg` and `rendered/agent-comparison.png`
- `purchase-workflow.mmd` → `rendered/purchase-workflow.svg` and `rendered/purchase-workflow.png`

The refreshed PNG dimensions are approximately 2,400 pixels wide. Use the `.mmd` source or matching SVG when editing; the PNGs are current raster exports. The workflow diagrams describe source behavior and are not screenshots of a live external provider.

## Re-capture instructions

If a current Groq UI screenshot is needed, run the app only with a new disposable SQLite path, then use the local browser at `http://127.0.0.1:<port>/`. Use synthetic medicine and batch values; do not open or reuse a shared database or production service. To capture a missing-configuration state, use a temporary environment with `GROQ_API_KEY` unset and do not claim generation was tested. Do not submit the synthetic purchase experience. Stop only the exact local app process started for capture and remove only its known temporary database.

For test evidence, run `python -m unittest discover -v`; the current captured image reflects the post-migration run. The test suite injects fake provider clients; describe its result as mocked/unit-level coverage. Do not attempt a live retain merely to obtain a screenshot. For a memory comparison, use a synthetic fixture harness and label it as mocked; direct import or execution of `compare_agent.py` runs its top-level provider workflow unless fake clients are injected first.

## Article placement and captions

- **Article 1:** `dashboard-synthetic.png` after inventory monitoring; use the current Mermaid architecture and memory-flow blocks in the article. State the dashboard uses synthetic local data.
- **Article 2:** `memory-comparison-synthetic-mocked-groq.png` after the `compare_agent.py` explanation; use the current Mermaid comparison block alongside it. State the example measures context difference only.
- **Article 3:** `purchase-experience-entry-synthetic.png` after request validation; use the current Mermaid memory-flow block near the adapter description. Do not use the historical provider-disabled screenshot.
- **Article 4:** `pharmacist-approval-interface-synthetic.png`, `purchase-workflow.png`, `expiry-aware-inventory-synthetic.png`, and `purchase-receipt-partial-synthetic.png` around the approval, expiry, and receipt sections.
- **Article 5:** `automated-tests-23-passed-groq.png` near the test discussion; `monitor-no-alert-mocked-test.png` near alert-gating; `memory-comparison-synthetic-mocked-groq.png` and the current Mermaid comparison block. Do not use the old Gemini-era comparison image.

No visual demonstrates live Hindsight retain, a full live recommendation endpoint, model quality, clinical outcomes, production use, or a real purchase.
