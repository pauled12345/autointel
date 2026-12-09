# AutoIntel

An Android app that reads a car's fault codes and live engine data through a
Bluetooth ELM327 OBD-II adapter and explains them in plain English. Every
explanation is checked against a database of about 9,500 OBD-II codes and shows
its source. Pro subscribers get an AI mechanic grounded in that database, plus
chat. There are also maintenance and fuel logs.

The authoritative design document is **[docs/architecture.md](docs/architecture.md)**.

## Stack

| Layer | Technology |
|---|---|
| Mobile | Flutter (Android), Provider |
| OBD-II | ELM327 over Bluetooth Classic (SPP), protocol handled on the phone |
| Backend | FastAPI, SQLAlchemy 2, Pydantic 2 |
| Database | PostgreSQL + pgvector on Neon (SQLite for local dev); Alembic migrations |
| AI | OpenAI `gpt-4o-mini` (Gemini supported), hybrid retrieval (exact + vector + full-text) |
| Auth | Email + password, JWT with server-side revocation |
| Billing | Google Play subscriptions, verified server-side, RTDN |
| Hosting | Render (API), Neon (database) |
| CI | GitHub Actions: backend on SQLite and Postgres, Flutter analyze + test |

## Status

| | Feature |
|---|---|
| **Works, tested** | Read/clear codes, six live PIDs, free KB diagnosis, Pro AI diagnosis with citations and safety warnings, chat, garage, fuel and maintenance logs, account deletion, Play purchase verification and subscription lifecycle, batched offline-safe sensor sync |
| **Built, not proven on real hardware/accounts** | Bluetooth with a real adapter and car (only a scripted fake adapter so far, see [docs/first-car-test.md](docs/first-car-test.md)); purchases on a real Play test track; vector/full-text retrieval on an ingested Postgres KB |
| **Not started** | Push notifications, password reset, vehicle-specific service bulletins, local (KES) repair prices |

Measured quality (dev set, 30 questions, RAG on): fact coverage 0.83, no
unsupported claims in 28 judged model answers, p50 latency 4.9 s, about
$0.0004 per diagnosis. Details and limits in [backend/eval/README.md](backend/eval/README.md).

## Backend setup (Windows)

```powershell
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env        # set OPENAI_API_KEY to get real AI answers
python -m pytest tests        # 209 offline tests, no keys needed
uvicorn main:app --reload     # http://localhost:8000/docs
```

On macOS/Linux use `source venv/bin/activate` and `cp`.

Locally the API uses SQLite and creates tables itself. Against Postgres
(staging/production) Alembic owns the schema:

```bash
alembic upgrade head
python -m database.schema_check   # confirms revision, pgvector and indexes
python -m rag.ingest              # load the knowledge base
```

Outside development the API refuses to start if the schema is behind, or if
`JWT_SECRET` is a default.

## Mobile setup

```bash
cd mobile
flutter pub get
flutter test
flutter run                                   # talks to http://127.0.0.1:8000
adb reverse tcp:8000 tcp:8000                 # lets a USB phone reach a local API
flutter build appbundle --release --dart-define=API_BASE_URL=https://autointel-api.onrender.com
```

On Windows, run Flutter builds and tests from a folder outside OneDrive; file
syncing interferes with the build directory.

## Layout

```
backend/   FastAPI app: routes, services, ai, rag, models, alembic, eval, tests
mobile/    Flutter app: screens, services (api, obd, billing, reading_sync), tests
docs/      architecture, deployment, Play launch, first car test, legal templates
RAG.md     Retrieval design notes
```

## Documents

- [docs/architecture.md](docs/architecture.md): how it works (authoritative)
- [docs/deploy-render-neon.md](docs/deploy-render-neon.md): deployment
- [docs/play-store-launch.md](docs/play-store-launch.md): Play Store checklist
- [docs/first-car-test.md](docs/first-car-test.md): real-car test plan
- [backend/eval/README.md](backend/eval/README.md): evaluation harness and results
- Legal templates (need a lawyer's review before publishing):
  [privacy](docs/privacy-policy.md), [terms](docs/terms-of-service.md),
  [disclaimer](docs/disclaimer.md), [account deletion](docs/delete-account.md)
- [docs/history/original-brief.md](docs/history/original-brief.md): original proposal (superseded)

No licence has been chosen yet, so all rights are reserved by default.
