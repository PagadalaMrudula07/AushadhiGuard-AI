# Publishing Guide

## Article lineup and visual assignments

| Article | Suggested cover | Assigned inline assets | Recommended tags |
|---|---|---|---|
| **How I Built a Pharmacy Memory System With Hindsight** | Current architecture diagram (Mermaid block in the article) | `screenshots/dashboard-synthetic.png`, `screenshots/purchase-experience-entry-synthetic.png`, current Mermaid memory workflow | FastAPI, agent memory, Hindsight, Groq, pharmacy inventory, system architecture |
| **What Hindsight Changed About My Pharmacy Agent's Context** | `screenshots/memory-comparison-synthetic-mocked-groq.png` | `screenshots/memory-comparison-synthetic-mocked-groq.png`, current Mermaid agent comparison | agent memory, prompt context, Hindsight, Groq, testing |
| **How I Connected Hindsight to a FastAPI Backend** | Current Mermaid memory workflow in the article | `screenshots/purchase-experience-entry-synthetic.png`, current Mermaid memory workflow | FastAPI, Python, API design, Hindsight, Groq, error handling |
| **Designing Pharmacy Decisions Around Hindsight and Human Approval** | `diagrams/rendered/purchase-workflow.png` | `screenshots/pharmacist-approval-interface-synthetic.png`, `diagrams/rendered/purchase-workflow.png`, `screenshots/expiry-aware-inventory-synthetic.png`, `screenshots/purchase-receipt-partial-synthetic.png` | human-in-the-loop, inventory, expiry tracking, pharmacy software, workflow design |
| **What Building With Hindsight Taught Me About Agent Reliability** | `screenshots/automated-tests-23-passed-groq.png` | `screenshots/automated-tests-23-passed-groq.png`, `screenshots/monitor-no-alert-mocked-test.png`, `screenshots/memory-comparison-synthetic-mocked-groq.png`, current Mermaid comparison diagram | software testing, agent reliability, mocked integrations, Python, Hindsight, Groq |

## Available visual files

- **Screenshots:** `content-submission/screenshots/` contains synthetic application states, the current post-migration test output, and older provider-specific captures.
- **Diagrams:** the `.mmd` Mermaid sources and all four SVGs are current. The architecture, memory-workflow, and agent-comparison PNGs were refreshed locally from their current SVGs; the purchase-workflow PNG/SVG is also current.
- **Evidence notes:** `content-submission/testing-report.md` and `content-submission/visual-guide.md` explain how each asset was produced and what it does not prove.

Every application screenshot uses an isolated local database with synthetic data. The purchase experience was not submitted. The current Groq interface was not captured; the provider-disabled UI and original side-by-side comparison are Gemini-era assets and must not be used as current evidence. The replacement comparison graphic uses captured prompts from a synthetic harness with fake Hindsight recall and a stubbed Groq helper. The test image reports 23 passed, 0 failed, and 0 skipped from the current test run; provider tests use fakes. None of the visuals demonstrates live retain, a full live recommendation endpoint, real inventory, or real purchasing.

## Manual publishing instructions

1. Publish one article at a time and preserve its title, code fences, Markdown links, and image captions.
2. Upload the assigned images with each article, preserving descriptive alt text. If the platform cannot resolve repository-relative paths, upload the named files from `screenshots/` and `diagrams/rendered/`, then update image URLs without changing captions or evidence labels.
3. Use the article's Mermaid blocks, current SVGs, or refreshed PNG exports. Keep the synthetic/mock captions when publishing the comparison graphic.
4. Preview the article after image upload. Check code wrapping, diagram readability on mobile, alt text, and caption placement.
5. Keep all synthetic/mock labels and provider-verification caveats. Do not imply that the comparison improved recommendations or that the test suite exercised live services.
6. Do not include `.env`, credentials, browser cookies, real pharmacist details, or actual returned memory text in publication images or article text.
7. Preserve the acknowledgment of Code.in as written in each article. Confirm any organization-specific wording externally if a more specific attribution is requested.

## Remaining verification blockers

- No current Groq UI screenshot or live Groq recommendation output was captured. The old provider-state screenshot is excluded from publication.
- No live Hindsight `retain()` was performed. The retain/recall workflow is documented and fake-client tests passed, but the screenshot and diagrams do not prove a live write.
- The complete authenticated `/recommendations` route was not exercised against both live providers.
- The synthetic before/after image demonstrates prompt-context change only; there are no recommendation-quality measurements or outcomes.
- The captured automated suite uses mocked provider clients and does not verify production credentials, PostgreSQL connectivity, deployment behavior, or clinical outcomes.
