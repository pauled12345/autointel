# AutoIntel — AI-Powered Smart Vehicle Diagnostic and Maintenance Assistant

Mobile app that connects to a car via an ELM327 Bluetooth OBD-II adapter, reads
fault codes and live sensor data, and uses an LLM (OpenAI or Gemini) to explain
what's wrong in plain English — alongside maintenance, fuel, and repair cost tracking.

## Tech Stack
- **Mobile:** Flutter
- **Backend:** FastAPI (Python)
- **Database:** PostgreSQL
- **AI:** OpenAI API or Gemini API (provider-agnostic client)
- **Auth:** Firebase Authentication
- **Notifications:** Firebase Cloud Messaging
- **OBD-II:** ELM327 Bluetooth adapter (Classic SPP or BLE — TBD, see Phase 3)
- **Deployment:** Docker → Railway / Render

## Getting Started — Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # fill in DATABASE_URL, Firebase, and LLM keys
```

You'll also need a Firebase service account JSON (Firebase Console → Project
Settings → Service Accounts → Generate new private key). Locally, save it at the
path in `FIREBASE_CREDENTIALS_PATH`; on Render, paste the whole JSON into the
`FIREBASE_CREDENTIALS_JSON` secret. Never commit it (`.gitignore` blocks the
usual file names). For tests and local work without Firebase, set
`ENVIRONMENT=development` and `AUTH_DISABLED=true`; the API refuses that
setting anywhere else.

Create the database and run migrations:
```bash
createdb autointel
alembic upgrade head
```

The baseline migration (`0001_initial_schema`) covers every table, including the
knowledge-base tables and pgvector objects. If your database was already created
by `Base.metadata.create_all()`, the migration skips tables that already exist,
so running `alembic upgrade head` is safe (or use `alembic stamp head`).

Run the API:
```bash
uvicorn main:app --reload
```
API docs available at `http://localhost:8000/docs`.

## Getting Started — Mobile

```bash
cd mobile
flutter pub get
flutterfire configure     # links the app to your Firebase project
flutter run
```

Point the app at your backend with `--dart-define=API_BASE_URL=...` (see
`mobile/README.md`). Until `flutterfire configure` has run, the app opens on a
"Sign-in is not set up" screen instead of crashing.

See `mobile/README.md` for details.

## Project Structure

```
AutoIntel/
├── backend/
│   ├── api/            # (reserved for versioned API composition, e.g. api/v1)
│   ├── routes/          # FastAPI routers (auth, vehicles, diagnostics, maintenance, fuel)
│   ├── services/        # firebase auth, LLM orchestration
│   ├── ai/              # LLM provider client (OpenAI / Gemini)
│   ├── obd/              # python-obd wrapper — LOCAL DEV/TEST UTILITY ONLY (see Phase 3 note)
│   ├── database/        # SQLAlchemy engine/session setup
│   ├── models/           # SQLAlchemy ORM models
│   ├── schemas/          # Pydantic request/response schemas
│   ├── prompts/          # LLM prompt templates
│   ├── utils/            # settings/config
│   ├── alembic/          # DB migrations
│   └── main.py
│
├── mobile/
│   └── lib/
│       ├── screens/      # UI screens
│       ├── widgets/      # reusable UI components
│       ├── services/     # auth, API client, OBD Bluetooth service
│       ├── models/       # Dart data models
│       └── providers/    # state management (Provider)
│
├── docs/
│   └── architecture.md   # data flow, auth flow, schema rationale
├── database/
│   └── schema.sql        # raw SQL reference matching the SQLAlchemy models
└── README.md
```

## Roadmap & Status

### Phase 1 — Project Foundation ✅ Done
- [x] Backend skeleton (FastAPI + SQLAlchemy models + Pydantic schemas)
- [x] PostgreSQL schema (users, vehicles, diagnostic_sessions, fault_codes,
      sensor_readings, maintenance_logs, fuel_logs)
- [x] Flutter app shell with provider-based state management

### Phase 2 — Authentication (Firebase) ✅ Done in code — needs your Firebase project
- [x] API verifies Firebase ID tokens on every request (`services/firebase_service.py`),
      with clear 401/403/503 answers and an `X-Auth-Error` header the app can read
- [x] Email/password accounts must verify their email before the API serves them
- [x] Google sign-in (Firebase provider flow, no extra package)
- [x] Local `users` row created on first request; old accounts link by **verified** email only
- [x] Password reset, resend verification, sign out on all devices (revokes tokens)
- [x] Delete account needs a sign-in from the last 5 minutes, removes the data and the Firebase user
- [x] App: sign in, create account, forgot password, Google, verify-email screen, token refresh + one retry on 401
- [x] Tests: 23 new API auth tests (`backend/tests/test_auth.py`), 38 new app tests (`mobile/test/auth/`)
- [ ] Create the Firebase project, turn on Email/Password and Google, run `flutterfire configure`
- [ ] Add the app's SHA-1/SHA-256 fingerprints in Firebase for Google sign-in on Android
- [ ] Put the service account JSON in Render as `FIREBASE_CREDENTIALS_JSON`

### Phase 3 — OBD-II Bluetooth Integration 🚧 In Progress — blocked
- [x] `backend/obd/obd_reader.py` — python-obd wrapper (DTC read, live PIDs, clear codes)
- [x] `mobile/lib/services/obd_service.dart` — BLE scan/connect stub (flutter_blue_plus)
- [ ] **Resolve architecture mismatch:** `python-obd` needs a local serial port, so it
      can't run on a deployed backend (Railway/Render). OBD reading must happen
      on-device in Flutter, then be POSTed to the API. `obd_reader.py` should be
      treated as a local dev/test utility only, not production code path.
- [ ] **Confirm adapter type** (Classic SPP vs BLE) — determines whether
      `flutter_blue_plus` (BLE) or `flutter_bluetooth_serial` (Classic) is the right package
- [ ] Implement real AT-command handshake + PID/DTC parsing in Flutter (`obd_service.dart`
      currently only opens a Bluetooth connection, no OBD protocol logic yet)
- [x] Live data polls one read at a time (no overlapping commands), ELM327 commands queue, readings reach the API every 10 s instead of every second
- [ ] Test ELM327 pairing + live read against an actual vehicle
- [ ] Wire parsed results into `POST /diagnostics/sessions/{id}/...` endpoints

### Phase 4 — AI Diagnostics ✅ Scaffolded, needs end-to-end testing
- [x] Provider-agnostic LLM client (`ai/llm_client.py`) — OpenAI / Gemini switch via `.env`
- [x] `services/llm_service.explain_fault_code()` — builds prompt, calls LLM, parses JSON response
- [x] Prompt template (`prompts/diagnostic_prompt.py`)
- [x] `fault_codes.ai_explanation` cached per code per session (schema supports it)
- [ ] Test full loop once Phase 3 delivers real fault codes: code in → explanation out → rendered in `diagnostics_screen.dart`
- [x] Retry/backoff, timeouts and a circuit breaker around LLM calls (`ai/resilience.py`)
- [x] Diagnosis cache per code + vehicle + description + prompt/KB/model version (fallbacks are never cached)
- [x] AI cost controls per user: 50 chat messages and 100 AI diagnoses a day, 6 chat messages a minute
      (`AI_CHAT_DAILY_LIMIT`, `AI_DIAGNOSIS_DAILY_LIMIT`, `AI_CHAT_PER_MINUTE`); cached answers are free;
      over the limit, chat answers 429 and diagnoses fall back to the verified KB answer
- [x] Chat requests capped (4,000 characters a message, 100 messages); only the last 12 messages go to the model

### Phase 5 — Maintenance & Fuel Tracking 🚧 Backend only
- [x] `maintenance_logs` / `fuel_logs` tables + models + schemas
- [x] `routes/maintenance.py`, `routes/fuel.py` API endpoints
- [ ] Flutter screens for maintenance & fuel entry/history (not yet in `mobile/lib/screens/`)
- [ ] Cost tracking / summary views

### Phase 6 — Notifications ✅ Done in code — needs Firebase Cloud Messaging on your project
- [x] FCM push via `services/notification_service.py` (`firebase-admin` multicast; dead tokens are removed)
- [x] Critical fault alerts: a high or critical fault code found in a scan sends a push
- [x] Maintenance reminders: the API checks oil change (180 days), tire rotation (180 days) and brake pads (365 days) every 6 hours while it is awake (`MAINTENANCE_REMINDER_INTERVAL_HOURS`), reminding at most once every 14 days per item. `python -m scripts.send_reminders` runs the same check from an external scheduler
- [x] Notification settings stored on the server (`GET/PUT /notifications/settings`), switches in Profile
- [x] Inbox: `GET /notifications`, mark one or all as read; pull to refresh in the app
- [x] Device tokens registered on sign-in and removed on sign-out, on "sign out on all devices" and on account deletion
- [ ] Fuel tips (switch exists, nothing is sent yet)
- [ ] iOS: APNs key in the Firebase console (Android works once `flutterfire configure` has run)

### Phase 7 — Polish & Deployment ⬜ Not started
- [x] Tighten CORS (now `CORS_ORIGINS`, empty by default; the native app ignores CORS)
- [x] Refuse to start outside development without Firebase credentials or with `AUTH_DISABLED`
- [x] Initial Alembic migration (`0001_initial_schema`) for all tables + pgvector objects
- [x] Alembic-only schema outside development: `backend/start.sh` runs `alembic upgrade head` before uvicorn, and the API logs a warning if the database is behind (`DB_AUTO_CREATE` overrides)
- [x] `backend/Dockerfile` (Python 3.12, non-root, health check) and `.dockerignore`
- [x] Python 3.12 pinned (`backend/.python-version`) and `psycopg2-binary` 2.9.10, which has wheels for newer Python too
- [x] Test that the migrations build exactly the schema the models describe (`tests/test_deploy.py`)
- [ ] Deploy to Railway or Render, connect managed Postgres
- [ ] Environment-specific config (dev/staging/prod)
- [ ] App icons, splash branding, store listing assets
- [x] Offline tests for config security, diagnosis cache, grounding guards, parsing (`pytest tests`)
- [ ] Route-level tests (auth flow, diagnostics endpoint)

## Legal & Compliance

- [`docs/disclaimer.md`](docs/disclaimer.md) — safety & liability disclaimer (read before publishing)
- [`docs/terms-of-service.md`](docs/terms-of-service.md) — terms of service
- [`docs/privacy-policy.md`](docs/privacy-policy.md) — privacy policy (required for the Play Store)
- [`docs/faq.md`](docs/faq.md) — frequently asked questions
- [`docs/ethics.md`](docs/ethics.md) — ethical considerations

These are **templates** — complete the placeholders (dates, contact email, and the
actual data your backend collects) and have them reviewed by a qualified attorney
for your jurisdiction before publishing.

## Known Issues
- `main.py` still calls `Base.metadata.create_all()` on startup as a local-dev
  fallback. The baseline migration in `alembic/versions/0001_initial_schema.py`
  is now the schema source of truth for deployments; run `alembic upgrade head`
  before going live.
- `create_all()` does not create the pgvector HNSW index or the full-text GIN
  index. Run `backend/rag/bootstrap.sql` once against Postgres before ingesting
  the knowledge base.
- `obd_reader.py`'s OBD connection calls are synchronous/blocking — if ever
  called from an async route directly, they'll block the event loop. Fine for
  a local CLI/test script; needs `run_in_threadpool` if it's ever called from FastAPI.
- No error handling in `obd_reader.py` for a failed/unreachable adapter connection.

See `docs/architecture.md` for how the pieces fit together.
