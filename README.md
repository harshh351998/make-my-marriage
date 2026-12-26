# Make My Marriage

Make My Marriage is a wedding planning and guest-experience platform. This repository uses a Next.js web client and a FastAPI modular monolith backed by PostgreSQL.

## Requirements

- Windows PowerShell
- Python 3.12 (the version used for the initial local setup)
- `uv` 0.14.x
- Node.js 26.x and npm 11.x
- PostgreSQL 18, installed natively on Windows

Docker is not used. Keep the existing PostgreSQL 14 installation separate and untouched.

## Repository layout

- `apps/web`: Next.js App Router frontend.
- `services/api`: FastAPI application, SQLAlchemy setup, Alembic configuration, and tests.
- `docs`: approved product and technical reference documents.
- `.github/workflows`: CI checks.

## Local environment files

Create these ignored local files from their examples:

```powershell
Copy-Item .env.example .env
Copy-Item services/api/.env.example services/api/.env
Copy-Item apps/web/.env.example apps/web/.env.local
```

The API reads the repository-root `.env` first and `services/api/.env` second. Values from the API file override the root file; process environment variables override both. The API reads these files by absolute paths, so commands can be started from `services/api` as shown below. Do not commit actual `.env` files.

The root `.env` holds shared, non-secret local defaults such as the database endpoint, runtime username and web origin. `services/api/.env` holds API-only overrides and credentials: the runtime `mmm_app` password and separate Alembic `mmm_migrator` credentials. Both files are read by the API using absolute paths, in that order; API-local values override root values, and process environment variables override both. Start the API from `services/api` using the commands below. FastAPI reads only `MMM_DB_USER` and `MMM_DB_PASSWORD`. Alembic reads only `MMM_MIGRATION_DB_USER` and `MMM_MIGRATION_DB_PASSWORD`, with separately configurable migration host, port and database name. Alembic fails if either migration credential is absent; it never falls back to runtime credentials.

Next.js reads `apps/web/.env.local` when started from `apps/web`; its `.env.example` is documentation only. `API_INTERNAL_BASE_URL` is server-only and is not prefixed with `NEXT_PUBLIC_`. No values in the current web example are intended for browser exposure. Only deliberately public, non-secret configuration may use `NEXT_PUBLIC_*`; never put credentials or tokens there.

The example PostgreSQL endpoint is `localhost:5434`; it is configurable and must be confirmed against the intended PostgreSQL 18 cluster before database bootstrap. The project database and roles require a separately authorized setup step. The application does not create databases, roles or tables, and must not use the PostgreSQL superuser.

## Python API

From the repository root:

```powershell
Set-Location services/api
uv sync --locked
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health endpoints:

- `GET http://127.0.0.1:8000/health/live` checks that the process responds.
- `GET http://127.0.0.1:8000/health/ready` checks runtime database connectivity only. It returns 503 when runtime credentials are absent or PostgreSQL is unavailable. It does not verify a schema revision.
- OpenAPI docs: `http://127.0.0.1:8000/docs`.

## Web frontend

In a separate PowerShell terminal:

```powershell
Set-Location apps/web
npm ci
npm run dev
```

Open `http://localhost:3000`.

## Checks

```powershell
# API
Set-Location services/api
uv run ruff check .
uv run ruff format --check .
uv run pytest

# Web
Set-Location apps/web
npm run lint
npm run typecheck
npm run build
```

## Database and migrations

Alembic is the sole schema migration authority. FastAPI uses only the non-superuser `mmm_app` runtime role. Alembic uses only `mmm_migrator`, configured separately in `services/api/.env`. Neither role is created by the application. Phase 1 has no migration revisions and this scaffold correction does not create tables, roles or databases or run migrations.

PostgreSQL-specific indexes, functions, triggers, deferred constraints and grants must be explicit, reviewed Alembic migration code. PostgreSQL 18 must remain separate from the existing PostgreSQL 14 installation.
