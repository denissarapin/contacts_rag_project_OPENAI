# Contacts CRM with AI Assistant

A production-style Django CRM for contact management with:
- classic web UI (session auth),
- secure REST API (JWT + throttling),
- AI assistant with retrieval (RAG + hybrid search),
- weather enrichment,
- async background processing (Celery + Redis),
- PostgreSQL + pgvector.

## Core Features

- Contact CRUD (web + API)
- Strict CSV import with English canonical schema
- Contact status management
- Weather data for contact cities (Open-Meteo + Nominatim)
- AI chat assistant connected to CRM data
- Hybrid retrieval: PostgreSQL full-text + vector embeddings + RRF ranking
- Token usage tracking for OpenAI requests
- Background jobs:
  - weather refresh,
  - embedding indexing,
  - batch weather prefetch.

## Tech Stack

- Python 3.11+
- Django 6
- Django REST Framework
- PostgreSQL 16 + `pgvector`
- Redis
- Celery + Celery Beat
- OpenAI API
- Bootstrap 5 + vanilla JavaScript
- Docker Compose

## Architecture Overview

- `config/`:
  - Django settings, root URLs, Celery bootstrap.
- `contacts/`:
  - `models.py`: domain models (`Contact`, `ContactStatus`, `OpenAIUsageRecord`)
  - `views.py`: web pages
  - `api_views.py` + `ai/api.py`: REST endpoints
  - `ai/`: chat service, prompts, RAG, embeddings, hybrid retrieval, usage logging
  - `tasks.py`: Celery tasks
  - `signals.py`: async embedding trigger on contact save
- `templates/` + `static/`: UI templates and frontend logic.

## Authentication & Security Model

- **Web UI** uses Django session authentication.
  - Login route: `/accounts/login/`
- **API** uses DRF auth:
  - Session auth (browser/admin usage)
  - JWT auth (external clients)
- Default DRF permission: `IsAuthenticated`
- Throttling enabled globally and by scope (`contacts_api`, `chat_api`, `chat_stream_api`)

JWT endpoints:
- `POST /api/auth/token/`
- `POST /api/auth/token/refresh/`

## API Endpoints

### Contacts API

- `GET /api/contacts/`
- `POST /api/contacts/`
- `GET /api/contacts/{id}/`
- `PUT /api/contacts/{id}/`
- `PATCH /api/contacts/{id}/`
- `DELETE /api/contacts/{id}/`

### AI Chat API

- `POST /api/chat/` - non-streamed reply
- `POST /api/chat/stream/` - streamed plain-text reply
- `GET /api/chat/history/` - session chat history
- `POST /api/chat/new/` - reset chat session

## Environment Variables

Use `.env.example` as a baseline.

### Required in practice

- `DJANGO_SECRET_KEY`
- `OPENAI_API_KEY` (for AI features)
- DB settings (`POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`)
- `REDIS_URL`

### Frequently tuned

- `DEBUG`, `ALLOWED_HOSTS`
- RAG: `RAG_MAX_CONTACTS`, `RAG_USE_HYBRID`, `RAG_PROMPT_TOKEN_BUDGET`, `RAG_INDEX_EMBEDDINGS`
- Chat memory: `CHAT_HISTORY_TTL`, `CHAT_HISTORY_MAX_MESSAGES`, rolling summary settings
- DRF throttle rates:
  - `DRF_USER_THROTTLE_RATE`
  - `DRF_CONTACTS_THROTTLE_RATE`
  - `DRF_CHAT_THROTTLE_RATE`
  - `DRF_CHAT_STREAM_THROTTLE_RATE`

## Quick Start (Docker, Recommended)

1) Create `.env`:

```bash
cp .env.example .env
```

2) Start services:

```bash
docker compose up --build
```

3) Create admin user:

```bash
docker compose exec web python manage.py createsuperuser
```

4) Open app:
- Web UI: `http://localhost:8000/`
- Admin: `http://localhost:8000/admin/`
- Login: `http://localhost:8000/accounts/login/`

## Local Development (without Docker)

1) Install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

2) Ensure PostgreSQL + Redis are running, then configure `.env`.

3) Run migrations:

```bash
python manage.py migrate
```

4) Start app:

```bash
python manage.py runserver
```

5) Start worker processes in separate terminals:

```bash
celery -A config worker -l info
celery -A config beat -l info
```

## Management Commands

- Backfill contact embeddings:

```bash
python manage.py backfill_contact_embeddings
```

- Normalize legacy Polish statuses to canonical English values:

```bash
python manage.py normalize_statuses
```

## Testing

Run full tests:

```bash
python manage.py test
```

With Docker:

```bash
docker compose exec web python manage.py test
```

## English Canonical Mode

The project now uses strict English canonical storage and retrieval:

- Canonical statuses: `new`, `in progress`, `lost`, `outdated`
- Canonical `job` values are English-only IT roles (e.g. `frontend developer`, `backend developer`, `devops engineer`, `data scientist`, `cloud engineer`).
- CSV import requires headers:
  - `first_name,last_name,phone_number,email,city,job,seniority,status`
- API and AI search are English-only; non-English queries are rejected.

Migration/rollout checklist:

1. Backup database before migration.
2. Run migrations:
   ```bash
   python manage.py migrate
   ```
3. Normalize legacy Polish statuses (if present):
   ```bash
   python manage.py normalize_statuses
   ```
4. Run tests and optionally reindex missing embeddings:
   ```bash
   python manage.py test
   python manage.py backfill_contact_embeddings --missing-only
   ```
5. Rollback strategy:
   - restore DB from backup snapshot if canonical migration validation fails.

## Notes

- This project expects PostgreSQL (not SQLite) because of full-text search and `pgvector`.
- If AI features are enabled, make sure `OPENAI_API_KEY` is valid.
- `celerybeat-schedule` is runtime state and should stay ignored by git.
