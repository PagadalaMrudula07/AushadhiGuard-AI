# Article validation report

## Word-count method

Counts below use Unicode word-boundary tokens with internal apostrophes and hyphens kept together, across each full Markdown file, including title, headings, links, image alt text and captions, and code. Counts were refreshed after the Groq migration; all five articles must remain within the requested 1,200-1,500-word range.

## Titles, counts, and referenced source files

| File | Title | Words | Source files referenced |
|---|---|---:|---|
| `article-01.md` | How I Built a Pharmacy Memory System With Hindsight | 1,464 | `inventory.py`, `database.py`, `schema.sql`, `schema.postgres.sql`, `DEPLOYMENT.md`, `app.py`, `hindsight_integration.py`, `groq_recommendations.py`, `compare_agent.py`, `auto_agent.py` |
| `article-02.md` | What Hindsight Changed About My Pharmacy Agent's Context | 1,397 | `compare_agent.py`, `hindsight_integration.py`, `app.py`, `groq_recommendations.py`, `inventory.py`, `auto_agent.py` |
| `article-03.md` | How I Connected Hindsight to a FastAPI Backend | 1,452 | `app.py`, `hindsight_integration.py`, `groq_recommendations.py`, `compare_agent.py`, `.env.example`, `DEPLOYMENT.md`, `test_hindsight_integration.py`, `test_groq_recommendations.py`, `test_api.py` |
| `article-04.md` | Designing Pharmacy Decisions Around Hindsight and Human Approval | 1,455 | `app.py`, `inventory.py`, `database.py`, `schema.sql`, `schema.postgres.sql`, `hindsight_integration.py`, `groq_recommendations.py`, `compare_agent.py`, `test_api.py` |
| `article-05.md` | What Building With Hindsight Taught Me About Agent Reliability | 1,440 | `inventory.py`, `groq_recommendations.py`, `compare_agent.py`, `hindsight_integration.py`, `test_hindsight_integration.py`, `test_groq_recommendations.py`, `auto_agent.py`, `test_auto_agent.py`, `app.py`, `test_api.py` |

## Structural validation

- Each article contains 3 or 4 fenced Python excerpts copied from repository implementations/tests.
- Each article contains all three requested Hindsight/Vectorize links, descriptive image alt text and figure captions, and a Code.in acknowledgment.
- No article contains the prohibited event term.
- Every article includes a code-grounded comparison between no-memory and memory-augmented context; none claims that memory changes deterministic reorder quantities or that a direct `reflect()` call exists.
- Each article states that recommendations are advisory and do not automatically purchase medicines.
- The articles use distinct primary narratives: system architecture, context semantics, FastAPI integration, pharmacist-controlled state transitions, and reliability/testing.
- All 17 fenced Python excerpts were checked against their mapped repository source files; each excerpt's code lines appear in the cited source (ignoring indentation).
- Article 3 was corrected to distinguish the import-time bank ID from the API URL and key read when a Hindsight client is created.

## Missing evidence and claims to verify before publication

- No explicit roadmap is present. A root `README.md` has since been added with reviewer setup and test instructions; do not attribute planned features to the project without a separate, current source.
- The repository does not establish a live deployment, production pharmacy usage, Groq recommendation outcomes, clinical or operational outcomes, or benchmark results. A later one-word synthetic smoke request checked model access only; the historical Gemini comparison predates the migration and is not Groq evidence.
- Existing provider tests use fakes/mocks; the articles do not claim live-provider or live-PostgreSQL validation.
- The exact relationship between Code.in and the project is not documented in the repository. The requested acknowledgment is phrased generally; confirm preferred wording if it must describe a specific contribution.
- Local application screenshots use synthetic data in an isolated database; the purchase-experience form was not submitted. No current Groq UI screenshot is available. The retained provider-disabled UI and original side-by-side prompt image are historical Gemini-era assets and are excluded from the articles. The replacement comparison image uses the synthetic harness and clearly marks its mocked boundary.
- The current test-result graphic was rendered from the actual post-migration unittest output; the no-alert image documents a mocked test. Provider behavior shown by tests is mocked; no image demonstrates live retain or a full live recommendation endpoint.
- The code uses a simplified fixed-usage/lead-time rule and pharmacist-entered outcomes. Any broader forecasting, automatic reconciliation, or memory-driven policy claim would require new implementation evidence.

## Recommended screenshots

| Article | Suggested image and caption focus |
|---|---|
| `article-01.md` | `screenshots/dashboard-synthetic.png` plus current Mermaid architecture and memory-flow blocks; captions identify synthetic data and no live retain. |
| `article-02.md` | `screenshots/memory-comparison-synthetic-mocked-groq.png` plus current Mermaid agent-comparison block; both label the comparison as context-only. |
| `article-03.md` | `screenshots/purchase-experience-entry-synthetic.png` plus a current Mermaid memory-flow block; no live submission or generation is implied. |
| `article-04.md` | `screenshots/pharmacist-approval-interface-synthetic.png`, `diagrams/rendered/purchase-workflow.png`, `screenshots/expiry-aware-inventory-synthetic.png`, and `screenshots/purchase-receipt-partial-synthetic.png`. |
| `article-05.md` | `screenshots/automated-tests-23-passed-groq.png`, `screenshots/monitor-no-alert-mocked-test.png`, `screenshots/memory-comparison-synthetic-mocked-groq.png`, and a current Mermaid comparison block; mocked boundaries are explicit. |

The Mermaid sources are current. The architecture, memory-workflow, and agent-comparison PNG exports were regenerated from the current SVGs; the purchase-workflow PNG/SVG remains current and provider-neutral.

## Editorial differences

1. **Article 1** tells the end-to-end architecture story and explains how the dashboard, inventory math, relational store, Hindsight, Groq, and approval workflow fit together.
2. **Article 2** focuses on the exact context delta between the no-memory and memory-augmented prompts, using `compare_agent.py` as the central example and avoiding effectiveness claims.
3. **Article 3** follows the HTTP request boundary from Pydantic validation through the Hindsight adapter, configuration, client lifecycle, and error mapping.
4. **Article 4** centers on operational authority: request states, receipt transactions, expiry-aware stock, legacy approvals, and why generated recommendations cannot purchase.
5. **Article 5** is a reliability review of empty versus failed recall, mocked tests, prompt limits, provider uncertainty, and reusable testing lessons.
