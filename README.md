# AushadhiGuard-AI

AushadhiGuard is a pharmacy inventory and purchasing decision-support application. It calculates low-stock alerts from inventory data, can add pharmacist-reported purchasing history through Hindsight, and uses Groq to generate advisory text. A recommendation does not create or approve a purchase; stock changes through the pharmacist-controlled request and receipt workflow.

## Run locally

Requirements: Python 3.10 or later.

In PowerShell, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and replace the `PHARMACIST_PASSWORD` placeholder with a local demo password. Provider keys are optional for the inventory dashboard; set `GROQ_API_KEY` and `HINDSIGHT_API_KEY` only if you intend to use those external services. Keep credentials in `.env` and never commit that file.

For a clean, synthetic SQLite database outside the repository, set a fresh path and start the server:

```powershell
$env:AUSHADHIGUARD_DB = Join-Path $env:TEMP ("aushadhiguard-review-" + [guid]::NewGuid().ToString("N") + ".db")
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). The new database is seeded with four sample medicines. The health endpoint is [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health); API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

If PowerShell blocks virtual-environment activation, run the environment's Python directly instead: `.venv\Scripts\python.exe -m pip install -r requirements.txt`, then `.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000`.

## Run tests

With the project environment active:

```powershell
python -m unittest discover -v
```

The current suite contains 23 tests. Provider tests use mocks; a passing suite does not verify live Groq or Hindsight credentials, PostgreSQL connectivity, or model quality.

## Provider configuration

The Groq adapter reads `GROQ_API_KEY` and optional `GROQ_MODEL` (default: `openai/gpt-oss-120b`). The Hindsight adapter reads `HINDSIGHT_API_KEY`, `HINDSIGHT_API_URL`, and `HINDSIGHT_BANK_ID`. `.env.example` lists the expected local settings with blank secret values. For PostgreSQL or Vercel deployment, see [DEPLOYMENT.md](DEPLOYMENT.md).

Do not use real pharmacy or patient data for an unapproved demo. Inventory and memory supplied to external providers are sent to those providers. Recommendations are decision support only, not medical advice or an automatic purchasing action.

## Review material

The five source-backed technical articles, validation report, test notes, visual guide, and diagrams are in [`content-submission/`](content-submission/). Synthetic screenshots and mocked comparison visuals are labeled; the documentation distinguishes mocked tests from live provider verification.
