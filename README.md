# AutoIntel — AI-Powered Smart Vehicle Diagnostic and Maintenance Assistant

Android app that connects to a car through an ELM327 Bluetooth OBD-II adapter, reads
fault codes and live sensor data, and uses an LLM (OpenAI or Gemini) to explain
what's wrong in plain English. Every explanation is checked against 9,500+ verified
fault codes. It also tracks maintenance and fuel and sends service reminders.

Free users get fault codes with the verified explanation. **AutoIntel Pro** (a Google
Play subscription) adds AI explanations for the driver's make, model and year, the
AI mechanic chat with saved history, and use of live sensor data.

Answers are short and direct. Airbag, brake and steering faults are never shown
below their real risk, and a code typed in the chat is answered from its
verified record.

The API is live at `https://autointel-api-nh0a.onrender.com` (Render free plan, with
Neon Postgres). See [`PROGRESS.md`](PROGRESS.md) for the current setup state.

## Tech Stack
- **Mobile:** Flutter (Provider, Dio), Android. Photo-led dark design with Barlow fonts,
  live gauges, and fl_chart for the fuel chart
- **Backend:** FastAPI (Python 3.12), SQLAlchemy, Alembic
- **Database:** PostgreSQL with pgvector (Neon in production)
- **AI:** OpenAI or Gemini (provider-agnostic client), with retrieval over a verified fault-code knowledge base
- **Auth:** Firebase Authentication (email/password and native Google sign-in)
- **Payments:** Google Play Billing subscriptions, verified on the server
- **Notifications:** Firebase Cloud Messaging
- **OBD-II:** ELM327 Bluetooth Classic (SPP) adapter, read on the phone
- **Deployment:** Render (Python service; `sh start.sh` runs migrations, then uvicorn),
  auto-deployed from `main`. A `Dockerfile` is included for other hosts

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

Point the app at your backend with `--dart-define=API_BASE_URL=...`, for example
`--dart-define=API_BASE_URL=https://autointel-api-nh0a.onrender.com` (see
`mobile/README.md`). **Always pass it:** without it the app talks to
`http://127.0.0.1:8000`. Until `flutterfire configure` has run, the app opens on a
"Sign-in is not set up" screen instead of crashing.

On Windows with the project in OneDrive, run `flutter test` from a copy outside
OneDrive. Release builds go to `C:\autointel-build` (see `PROGRESS.md`).

## Testing

```bash
cd backend && python -m pytest tests        # 290 tests, offline: no keys or database needed
cd mobile && flutter test                   # 126 tests
```

- `backend/tests/test_rag_accuracy.py` (124 cases) checks the AI pipeline:
  - The knowledge base matches the standard meaning of common codes.
  - Safety faults keep their minimum severity.
  - A model that invents causes, prices or sources is overruled by the verified record.
  - Codes typed in chat are grounded.
- `python -m eval.run_eval --rag on --label <name>` (from `backend/`, needs an LLM key)
  scores 30 real questions with the live model. Run it before and after any prompt or
  model change; results go to `backend/eval/results/`.

To deploy the API, follow [`docs/deploy-render-neon.md`](docs/deploy-render-neon.md).
For the Play Store, see [`docs/play-store-launch.md`](docs/play-store-launch.md).

See `mobile/README.md` for details.

## Project Structure

```
AutoIntel/
├── backend/
│   ├── api/            # (reserved for versioned API composition, e.g. api/v1)
│   ├── routes/          # FastAPI routers (auth, vehicles, diagnostics, chat, maintenance,
│   │                    #   fuel, notifications, billing)
│   ├── services/        # Firebase auth, LLM orchestration, AI limits, Pro plans,
│   │                    #   push notifications, maintenance reminder scheduler
│   ├── ai/              # LLM provider client (OpenAI / Gemini), retries and circuit breaker
│   ├── rag/             # fault-code knowledge base: build, embed, retrieve; safety.py
│   │                    #   sets minimum severities for airbag, brake and steering faults
│   ├── eval/            # diagnosis quality checks (30 questions) and saved results
│   ├── finetune/        # fine-tuning data preparation
│   ├── obd/             # python-obd wrapper — LOCAL DEV/TEST UTILITY ONLY
│   ├── scripts/         # send_reminders (for an external scheduler)
│   ├── database/        # SQLAlchemy engine/session setup
│   ├── models/          # SQLAlchemy ORM models
│   ├── schemas/         # Pydantic request/response schemas
│   ├── prompts/         # LLM prompt templates
│   ├── utils/           # settings/config
│   ├── alembic/         # DB migrations
│   ├── tests/           # pytest suite
│   └── main.py
│
├── mobile/
│   ├── lib/
│   │   ├── screens/     # UI screens
│   │   ├── widgets/     # shared UI pieces: photo headers, panels, gauges, car switcher,
│   │   │                #   loading and error states
│   │   ├── theme/       # colours, fonts and shapes
│   │   ├── utils/       # formatting, currency, severity colours
│   │   ├── services/    # auth, API client, billing, push, OBD (services/obd/: ELM327
│   │   │                #   client, Bluetooth Classic transport, DTC/PID parsers)
│   │   ├── models/      # Dart data models
│   │   └── providers/   # state management (Provider)
│   ├── assets/          # photos (CC0, see assets/images/CREDITS.md) and Barlow fonts (OFL)
│   └── test/            # flutter tests
│
├── docs/
│   ├── architecture.md          # data flow, auth flow, schema rationale
│   ├── deploy-render-neon.md    # deploying the API
│   ├── play-store-launch.md     # store release steps
│   └── first-car-test.md        # checklist for the first real-car test
├── database/
│   └── schema.sql       # raw SQL reference matching the SQLAlchemy models
├── PROGRESS.md          # setup progress and notes
└── README.md
```

## Roadmap & Status

### Phase 1 — Project Foundation ✅ Done
- [x] Backend skeleton (FastAPI + SQLAlchemy models + Pydantic schemas)
- [x] PostgreSQL schema (users, vehicles, diagnostic_sessions, fault_codes,
      sensor_readings, maintenance_logs, fuel_logs)
- [x] Flutter app shell with provider-based state management

### Phase 2 — Authentication (Firebase) ✅ Done, live
- [x] API verifies Firebase ID tokens on every request (`services/firebase_service.py`),
      with clear 401/403/503 answers and an `X-Auth-Error` header the app can read
- [x] Email/password accounts must verify their email before the API serves them
- [x] Google sign-in with the native account picker (`google_sign_in` 7.2 + `signInWithCredential`,
      `lib/services/google_id_token_source.dart`); works on a phone
- [x] Local `users` row created on first request; old accounts link by **verified** email only
- [x] Password reset, resend verification, sign out on all devices (revokes tokens)
- [x] Delete account needs a sign-in from the last 5 minutes, removes the data and the Firebase user
- [x] App: sign in, create account, forgot password, Google, verify-email screen, token refresh + one retry on 401
- [x] Tests: API auth tests (`backend/tests/test_auth.py`), app tests (`mobile/test/auth/`)
- [x] Firebase project `autointel-ce49a` with Email/Password and Google, `flutterfire configure` done
- [x] Debug and release SHA-1/SHA-256 fingerprints added in Firebase
- [x] Service account JSON set on Render as `FIREBASE_CREDENTIALS_JSON`
- [ ] Add Play's app signing key fingerprints once the app is on Google Play

### Phase 3 — OBD-II Bluetooth Integration ✅ Done in code — needs a real-car test
- [x] OBD is read on the phone and sent to the API; `backend/obd/obd_reader.py` is a local dev/test utility only
- [x] Adapter type: ELM327 Bluetooth Classic (SPP) via `flutter_bluetooth_serial`; BLE-only adapters are not supported
- [x] ELM327 client with AT-command setup, a command queue, and DTC and PID parsing (`mobile/lib/services/obd/`)
- [x] Live data polls one read at a time (no overlapping commands), and readings reach the API every 10 s instead of every second
- [x] Results go to the API: diagnostic sessions, fault codes and sensor readings (`/diagnostics/...`)
- [x] Clear Codes asks for confirmation first, because it also erases freeze-frame data and readiness checks
- [ ] Test ELM327 pairing and a live read on a real car ([`docs/first-car-test.md`](docs/first-car-test.md))

### Phase 4 — AI Diagnostics ✅ Done, tested against the live API
- [x] Provider-agnostic LLM client (`ai/llm_client.py`) — OpenAI / Gemini switch via `.env`
- [x] `services/llm_service.explain_fault_code()` — builds prompt, calls LLM, parses JSON response
- [x] Answers grounded in a knowledge base of 9,500+ verified fault codes (`rag/`), with the source shown
- [x] Prompt template (`prompts/diagnostic_prompt.py`)
- [x] Retry/backoff, timeouts and a circuit breaker around LLM calls (`ai/resilience.py`)
- [x] Diagnosis cache per code + vehicle + description + prompt/KB/model version (fallbacks are never cached)
- [x] AI cost controls per user: 50 chat messages and 100 AI diagnoses a day, 6 chat messages a minute
      (`AI_CHAT_DAILY_LIMIT`, `AI_DIAGNOSIS_DAILY_LIMIT`, `AI_CHAT_PER_MINUTE`); cached answers are free;
      over the limit, chat answers 429 and diagnoses fall back to the verified KB answer
- [x] Chat requests capped (4,000 characters a message, 100 messages); the app sends the newest 40, and only the last 12 go to the model
- [x] Short, direct answers (prompt `2026.12.25-1`): diagnoses in 2-3 sentences starting with the fault's official name; chat answers first and stays brief, and trailing filler is trimmed
- [x] Chat helps with repair quotes, used-car checks (readiness monitors) and parts sellers, without guessing prices
- [x] Safety floor (`rag/safety.py`): airbag, brake-fluid and ABS faults are at least "high"; steering, tyre pressure and brake lamps at least "medium". The OBDex import rates all body codes "low"
- [x] Codes typed in a chat message (up to 3) are looked up in the verified knowledge base
- [x] Models that reject `reasoning_effort` (e.g. gpt-4o-mini) are retried without it
- [x] Eval on 30 questions (gpt-4o-mini, retrieval on): fact coverage 0.92, citation precision 1.00, median 5.3 s
- [x] The server stops retrying the AI after 60 s; the app waits up to 120 s
- [x] End-to-end against the live API: a P0171 diagnosis returns a severity and an explanation
- [ ] Full loop from a real car: code read → explanation shown in `diagnostics_screen.dart`

### Phase 5 — Maintenance & Fuel Tracking ✅ Done
- [x] `maintenance_logs` / `fuel_logs` tables + models + schemas
- [x] `routes/maintenance.py`, `routes/fuel.py` API endpoints
- [x] App screens for adding and listing services and fill-ups
- [x] Fuel summary: total litres, total cost and average economy (fill-ups without an odometer reading are skipped)
- [x] A save is only shown once the server has stored it. If it fails, the dialog stays open with the reason
      and what was typed. A failed load offers Retry
- [x] Home, Maintenance and Fuel follow the selected car, with chips to switch cars
- [x] Prices in the currency chosen in Profile (guessed from the phone's region)
- [x] The API limits text lengths and rejects negative costs, litres and odometer readings

### Phase 6 — Notifications ✅ Done in code — needs Firebase Cloud Messaging on your project
- [x] FCM push via `services/notification_service.py` (`firebase-admin` multicast; dead tokens are removed)
- [x] Critical fault alerts: a high or critical fault code found in a scan sends a push
- [x] Maintenance reminders: the API checks oil change (180 days), tire rotation (180 days) and brake pads (365 days) every 6 hours while it is awake (`MAINTENANCE_REMINDER_INTERVAL_HOURS`), reminding at most once every 14 days per item. `python -m scripts.send_reminders` runs the same check from an external scheduler
- [x] Notification settings stored on the server (`GET/PUT /notifications/settings`), switches in Profile
- [x] Inbox: `GET /notifications`, mark one or all as read; pull to refresh in the app
- [x] Device tokens registered on sign-in and removed on sign-out, on "sign out on all devices" and on account deletion
- [ ] Fuel tips (switch exists, nothing is sent yet)
- [ ] iOS: APNs key in the Firebase console (Android works once `flutterfire configure` has run)

### Phase 7 — Polish & Deployment 🚧 Deployed, store release pending
- [x] Tighten CORS (now `CORS_ORIGINS`, empty by default; the native app ignores CORS)
- [x] Refuse to start outside development without Firebase credentials or with `AUTH_DISABLED`
- [x] Initial Alembic migration (`0001_initial_schema`) for all tables + pgvector objects
- [x] Alembic-only schema outside development: `backend/start.sh` runs `alembic upgrade head` before uvicorn, and the API logs a warning if the database is behind (`DB_AUTO_CREATE` overrides)
- [x] `backend/Dockerfile` (Python 3.12, non-root, health check) and `.dockerignore`
- [x] Python 3.12 pinned (`backend/.python-version`) and `psycopg2-binary` 2.9.10, which has wheels for newer Python too
- [x] Test that the migrations build exactly the schema the models describe (`tests/test_deploy.py`)
- [x] Deployed to Render with Neon Postgres; `sh start.sh` runs migrations on every deploy
- [x] Offline tests for config security, diagnosis cache, grounding guards, parsing (`pytest tests`)
- [x] Route-level tests (auth, API flow, billing, notifications)
- [x] `ENVIRONMENT` defaults to production on Render (`RENDER` is set there)
- [x] New design: photo headers, Barlow type, live gauges, and motion that respects reduced-motion settings
- [ ] App icons, splash branding, store listing assets
- [ ] Release on Google Play ([`docs/play-store-launch.md`](docs/play-store-launch.md))

### Phase 8 — AutoIntel Pro (Google Play subscriptions) ✅ Done in code
- [x] `POST /billing/play/verify` checks a purchase with Google Play (subscriptionsv2) before granting Pro;
      `GET /billing/plan` returns the plan
- [x] Monthly renewals keep Pro: when a stored expiry has passed, the server asks Google again,
      at most once an hour per user; if Google can't be reached, the user stays on free
- [x] Paywall screen with Restore purchase; AI chat answers 402 on the free plan so the app can show it
- [x] Manual grants (`source = 'manual'`) for testers, never sent to Google; `BETA_ALL_PRO` gives everyone Pro
- [ ] Create the subscription in Play Console (`PLAY_PRODUCT_IDS`, default `autointel_pro_monthly`)

### Phase 9 — AI chat history ✅ Done, live
- [x] Conversations saved on the server (`chat_conversations`, `chat_messages`; migration `0005`)
- [x] `GET /chat/conversations`, `GET /chat/conversations/{id}`, `DELETE /chat/conversations/{id}`;
      other people's chats return 404, and history stays readable after Pro ends
- [x] App: Chat history screen (dates, message counts, delete with confirmation); reopen and continue a chat; New chat
- [x] Deleting the account deletes its chats, and the privacy policy says chats are stored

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
- **Render free plan:** the API sleeps after 15 minutes without requests, and the
  first request after that takes 30–60 s. The app shows a spinner and a "Saving…"
  note meanwhile. Maintenance reminders are only checked while the API is awake;
  for regular reminders, run `python -m scripts.send_reminders` daily from an
  external scheduler (see `docs/deploy-render-neon.md`).
- **`gpt-4o-mini` retires on 2027-01-14.** If Render sets `OPENAI_MODEL=gpt-4o-mini`,
  change it to `gpt-6-luna` (the default) before then.
- Vector search only helps once the knowledge base is ingested into Neon
  (`python -m rag.ingest`). Until then, retrieval uses the exact code lookup.
- A saved conversation has no size limit yet; the history list shows the newest 100.
- In development only, `main.py` calls `Base.metadata.create_all()` on startup.
  Deployments use the Alembic migrations (`start.sh` runs `alembic upgrade head`).
- `create_all()` does not create the pgvector HNSW index or the full-text GIN
  index. Run `backend/rag/bootstrap.sql` once against Postgres before ingesting
  the knowledge base.
- `obd_reader.py`'s OBD connection calls are synchronous/blocking — if ever
  called from an async route directly, they'll block the event loop. Fine for
  a local CLI/test script; needs `run_in_threadpool` if it's ever called from FastAPI.
- No error handling in `obd_reader.py` for a failed/unreachable adapter connection.

See `docs/architecture.md` for how the pieces fit together.
