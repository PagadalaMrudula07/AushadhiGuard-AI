# Vercel deployment

Vercel runs the FastAPI application from `app.py`. PostgreSQL is used for
persistent inventory because Vercel Functions do not provide durable local
SQLite storage.

## Migrate the existing SQLite database

Create an empty PostgreSQL database, for example through Vercel Marketplace
with Neon, and keep its connection string private. Before the first Vercel
deployment, set `DATABASE_URL` locally in the ignored `.env` file and run:

```powershell
python migrate_sqlite_to_postgres.py
```

The migration copies medicines, pharmacist password hashes, purchase requests,
batches, and receipts. It refuses to write if the destination tables already
contain data. Do not commit `.env` or the SQLite database.

If you do not need the existing data, skip the migration. On first startup, the
app creates its PostgreSQL schema and seeds the default medicines.

## Deploy

1. Import `PagadalaMrudula07/AushadhiGuard-AI` in Vercel. The root `app.py` and
   `requirements.txt` are detected automatically; no build command is needed.
2. Add these environment variables to the Vercel project. Enter secrets only
   in Vercel, not in Git:
   - `DATABASE_URL`: the PostgreSQL connection string; use the provider's
     pooled URL when available.
   - `AUSHADHIGUARD_SESSION_SECRET`: a private random value. Generate one
     locally with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   - `PHARMACIST_PASSWORD`: required when starting with a new, empty database.
     Existing pharmacist hashes are copied by the migration script.
   - `GEMINI_API_KEY` and `HINDSIGHT_API_KEY`: optional; needed for their
     respective AI features.
3. Deploy from Vercel. Use the generated `*.vercel.app` URL and verify
   `/health` returns `{"status":"ok"}`.

The deployment refuses to start with PostgreSQL if the session secret is
missing. Keep database and provider credentials in Vercel environment
variables, never in the repository.
