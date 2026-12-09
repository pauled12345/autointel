# AutoIntel — Architecture and Developer Guide

AutoIntel is an Android app that plugs into a car through a Bluetooth ELM327
OBD-II adapter, reads fault codes and live engine data, and explains them in
plain English. Every explanation is checked against a database of 9,533 verified
fault codes, so the answer shows its source instead of guessing.

This document is the starting point for any developer joining the project: what
the pieces are, how a scan flows through them, and the rules the code relies on.

---

## 1. The system at a glance

```mermaid
flowchart LR
    Car["Car ECU"] -- OBD-II --> ELM["ELM327 adapter"]
    ELM -- "Bluetooth Classic (SPP)" --> App["Flutter app<br/>(Android)"]
    App -- "HTTPS + JWT" --> API["FastAPI backend<br/>(Render)"]
    API --> DB[("Postgres<br/>(Neon)")]
    API --> KB["OBDex knowledge base<br/>9,533 codes, bundled"]
    API -- "Pro only" --> LLM["OpenAI<br/>gpt-4o-mini"]
    App -- "subscriptions" --> Play["Google Play Billing"]
    API -- "verify purchase" --> PlayAPI["Play Developer API"]
```

Three ideas shape the whole design:

1. **The phone talks to the car; the server explains.** OBD reading happens
   on-device over Bluetooth, because a cloud server cannot reach a serial port in
   a car. The app sends only the decoded codes and readings to the API.
2. **Facts come from a database, not from the AI.** Causes, symptoms, costs and
   severity are copied from a verified record. The AI only turns those facts into
   readable advice for a specific car. This is what keeps answers from being
   invented.
3. **Everything fails soft.** If the AI provider, the cache or the vector search
   is down, the driver still gets a cited answer from the knowledge base. A
   diagnosis request never returns a 500 because of the AI stack.

---

## 2. Tech stack

| Layer | Technology | Notes |
|---|---|---|
| Mobile | Flutter 3.24 (Dart 3), Provider | Android target API 36 (Play requirement) |
| OBD link | `flutter_bluetooth_serial` (Bluetooth Classic SPP) | ELM327 AT protocol implemented in Dart |
| Billing | `in_app_purchase` (Google Play subscriptions) | Verified server-side |
| HTTP client | Dio | 30 s connect / 75 s receive (Render cold starts) |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2 | |
| Auth | Email + password, PBKDF2-SHA256 (200k iterations), JWT (HS256, 30 days) with server-side revocation | No Firebase (removed) |
| Database | PostgreSQL on Neon (SQLite locally) | pgvector for embeddings; schema owned by Alembic |
| AI | OpenAI `gpt-4o-mini` (Gemini also supported) | Structured JSON output |
| Embeddings | Gemini `gemini-embedding-001`, 768 dims | Only for vector search |
| Knowledge base | OBDex (CC0, public domain) | 9,533 generic codes, cited per code |
| Hosting | Render (web service), Neon (database) | Blueprint in `render.yaml` |
| Tests | pytest (209 tests, 70% line coverage), flutter_test (44 tests) | Offline, no keys needed; CI also runs on Postgres |
| CI | GitHub Actions (`.github/workflows/ci.yml`) | SQLite tests, Postgres/pgvector migrations + tests, Flutter |

---

## 3. Repository map

```
AutoIntel/
├── backend/
│   ├── main.py              # FastAPI app, middleware, startup schema check
│   ├── alembic/             # Migrations: the production schema
│   ├── database/            # Engine/pool, schema_check (revision, pgvector, indexes)
│   ├── routes/              # HTTP endpoints (see section 6)
│   ├── services/
│   │   ├── llm_service.py   # The diagnosis pipeline: retrieve → prompt → lock → cache
│   │   ├── entitlements.py  # Free vs Pro, Play verification, RTDN, reconciliation
│   │   ├── auth_service.py  # Password hashing, JWT, revocation, get_current_user
│   │   └── usage.py         # Per-user daily LLM caps
│   ├── utils/               # config, rate_limit, observability (JSON logs, request ids)
│   ├── ai/
│   │   ├── llm_client.py    # OpenAI / Gemini wrapper with structured output
│   │   ├── resilience.py    # Retries with backoff, timeouts, circuit breaker
│   │   └── schemas.py       # Diagnosis model: the wire format the app reads
│   ├── rag/
│   │   ├── dtc_store.py     # In-memory exact lookup over the bundled KB
│   │   ├── retrieve.py      # Hybrid retrieval: exact + vector + full-text, RRF
│   │   ├── build_kb.py      # OBDex YAML → kb/public/obdex_dtc.jsonl
│   │   ├── ingest.py        # Embed and upsert the KB into pgvector
│   │   └── kb/public/       # obdex_dtc.jsonl (committed, CC0)
│   ├── prompts/             # System prompts and prompt builders
│   ├── models/              # SQLAlchemy tables
│   ├── schemas/             # Pydantic request/response models (pids.py: sensor rules)
│   ├── eval/                # Dev set (30) + held-out set (155), metrics, results
│   └── tests/               # pytest suite
├── mobile/lib/
│   ├── screens/             # UI (diagnostics, garage, chat, paywall, ...)
│   ├── providers/           # State (auth, vehicles, notifications)
│   ├── services/
│   │   ├── obd/             # Transport, ELM327 client, DTC/PID parsers, adapter picker
│   │   ├── api_service.dart # Backend client (retries idempotent calls, 401 → sign-in)
│   │   ├── reading_sync.dart # Batched, offline-safe sensor uploads
│   │   └── billing_service.dart
│   └── models/              # Dart data classes (AiDiagnosis, Dtc, Vehicle, ...)
├── docs/                    # This guide, launch checklist, legal pages
├── RAG.md                   # Full design spec for retrieval
└── render.yaml              # Render deployment blueprint
```

---

## 4. A scan, end to end

```mermaid
sequenceDiagram
    participant D as Driver
    participant A as App
    participant E as ELM327
    participant S as API
    participant K as KB store
    participant L as OpenAI

    D->>A: Tap "Run Full Diagnostic"
    A->>E: ATZ, ATE0, ATSP0, 0100 (protocol search, up to 20 s)
    E-->>A: OK / SEARCHING... 41 00 ...
    A->>E: 03 (read stored codes)
    E-->>A: 43 02 01 71 03 01
    A->>A: Parse → P0171, P0301
    A->>S: POST /diagnostics/fault-codes {session_id, "P0171"}
    S->>S: Validate code format, check ownership, check plan
    alt Free plan
        S->>K: lookup("P0171")
        K-->>S: verified record
        S-->>A: Cited diagnosis (tier "free", no AI cost)
    else Pro plan
        S->>S: Diagnosis cache hit? → return in ~10 ms
        S->>K: Hybrid retrieval (exact + vector + full-text)
        S->>L: Grounded prompt + REFERENCE MATERIAL
        L-->>S: JSON diagnosis
        S->>S: Lock facts to record, drop invented prices, cap confidence
        S-->>A: Cited diagnosis (tier "pro"), cached for next time
    end
    A->>D: Explanation, causes, cost, Verified badge, sources
```

The answer is stored on the `fault_codes` row (`ai_explanation`, JSON), so the
history screen never needs to call the AI again.

---

## 5. Mobile app

### Layers

| Layer | Responsibility | Examples |
|---|---|---|
| Screens | UI and user flow | `diagnostics_screen.dart`, `paywall_screen.dart` |
| Providers | App state, notify the UI | `AuthProvider`, `VehicleProvider` |
| Services | Talk to the outside world | `ApiService`, `BillingService`, `ObdService` |
| OBD stack | Bluetooth and the ELM327 protocol | `services/obd/*` |
| Models | Parse JSON into typed objects | `AiDiagnosis`, `Dtc`, `Vehicle` |

### The OBD stack

```mermaid
flowchart TB
    UI["diagnostics_screen.dart"] --> OS["ObdService"]
    OS --> AP["adapter_picker.dart<br/>which paired device is the adapter?"]
    OS --> EC["Elm327Client<br/>AT commands, '>' prompt, timeouts"]
    EC --> T["ObdTransport (interface)"]
    T --> BT["BluetoothClassicTransport<br/>(real SPP link)"]
    UI --> DS["DiagnosticsService"]
    DS --> DP["dtc_parser.dart<br/>Mode 03 → P0171"]
    DS --> PP["pid_parser.dart<br/>Mode 01 → RPM, °C, %"]
```

Things that only show up with real hardware, all handled and tested:

- **CAN count byte.** On cars since about 2008, a Mode 03 reply starts with the
  number of codes (`43 02 …`). The parser tells the formats apart by the parity
  of the byte count, so it doesn't invent codes like `P0201`.
- **Multi-frame and multi-ECU replies.** Numbered frames (`0:`, `1:`) are stitched
  together; replies from the engine and transmission are merged and de-duplicated.
- **Protocol search.** The first OBD request can take ~10 s while the adapter
  detects the protocol, so `initialize()` runs it with a 20 s timeout.
- **One command at a time.** `Elm327Client` queues commands; the adapter answers
  strictly in order, and the live poll used to overlap itself on slow clones.
- **Late replies.** A reply that arrives after its command timed out is drained
  and discarded before the next command is written.
- **Reply validation.** A Mode 01 reply is used only if it is a `41` response for
  the PID that was asked for, long enough, and inside the J1979 range. Error
  replies (`NO DATA`, `?`, `STOPPED`, …) give no reading; a slow or unsupported
  PID is skipped without stopping live data.
- **Clone adapters.** Non-ASCII bytes at power-up are tolerated instead of
  crashing the stream.
- **Choosing the adapter.** Phones have many paired devices. The app uses the
  adapter that last worked, else the only device whose name looks like an
  adapter (`OBD`, `ELM`, `V-LINK`, …), else asks the user.

`ObdTransport` is an interface, which is how the whole stack is unit-tested with
a scripted fake adapter (`mobile/test/elm327_client_test.dart`).

### Sensor sync

Live readings are queued by `ReadingSync` and uploaded every 10 s to
`/diagnostics/sensor-readings/batch`. Each reading carries a random `client_id`;
the server skips ids it already has, so retrying after a lost response never
duplicates data. Unsent readings are persisted (bounded at 5,000) and sent on
the next run; batches the server permanently rejects (4xx) are dropped.

### Auth and billing on the device

- The JWT is held in `ApiService.token` and persisted, so a restart doesn't sign
  the driver out; it is restored at startup only while unexpired.
- Any 401 on an authenticated call (expired, revoked by a sign-out elsewhere or
  a password change, deleted account) returns the app to the sign-in screen.
  Signing out also revokes the token on the server.
- `BillingService` buys through Google Play with the account's `account_ref` as
  the obfuscated account id, sends the purchase token to the server, and
  **acknowledges the purchase only after the server has verified it**. If
  verification fails, Play redelivers the purchase on the next launch.
- Release builds allow HTTPS only; plain HTTP is permitted just for
  `127.0.0.1`, `localhost` and `10.0.2.2` (`res/xml/network_security_config.xml`).

---

## 6. Backend API

All endpoints except `/auth/register`, `/auth/login` and `/health` need
`Authorization: Bearer <jwt>`. Every query is scoped to the signed-in user.

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/register` | Create an account, returns a JWT (rate limited per IP) |
| POST | `/auth/login` | Sign in, returns a JWT (rate limited per IP and per account) |
| GET | `/auth/me` | The signed-in user |
| POST | `/auth/logout` | Revoke every token for this account |
| POST | `/auth/change-password` | New password; revokes other sessions, returns a fresh token |
| DELETE | `/auth/me` | Delete the account and all its data (password re-checked) |
| GET / POST | `/vehicles/` | List / add vehicles |
| GET | `/vehicles/{id}` | One vehicle |
| POST | `/diagnostics/sessions` | Start a session (idempotent with `client_id`) |
| POST | `/diagnostics/sessions/{id}/end` | End it (idempotent) |
| POST | `/diagnostics/fault-codes` | Report a code; returns the stored diagnosis (idempotent per session + code) |
| GET | `/diagnostics/sessions/{id}/fault-codes` | Codes and diagnoses for a session |
| POST | `/diagnostics/sensor-readings` | Store one live reading |
| POST | `/diagnostics/sensor-readings/batch` | Up to 500 readings, de-duplicated by `client_id` |
| POST | `/chat/` | AI mechanic chat (Pro; free users get 402; bounded input; daily cap) |
| GET | `/billing/plan` | `free` or `pro`, plus `account_ref`; re-checks a lapsed subscription |
| POST | `/billing/play/verify` | Verify a Google Play subscription |
| POST | `/billing/play/rtdn?token=…` | Play Real-time Developer Notifications (Pub/Sub push) |
| GET / POST | `/maintenance/…`, `/fuel/…` | Maintenance and fuel logs |
| GET | `/health`, `/health/db` | Liveness, database check |

Interactive docs: `http://localhost:8000/docs` when running locally.

### Data model

```mermaid
erDiagram
    users ||--o{ vehicles : owns
    users ||--o| entitlements : "has plan"
    vehicles ||--o{ diagnostic_sessions : has
    vehicles ||--o{ maintenance_logs : has
    vehicles ||--o{ fuel_logs : has
    diagnostic_sessions ||--o{ fault_codes : contains
    diagnostic_sessions ||--o{ sensor_readings : contains
    kb_chunks
    diagnosis_cache
    kb_meta
```

- IDs are UUIDs. Retried writes are de-duplicated by `client_id` (sessions,
  readings) or by `(session_id, code)` (fault codes), enforced by unique indexes.
- `fault_codes.code` is exactly what the vehicle reported (validated and
  uppercased). Nothing the model returns is ever written there.
- Sensor readings are validated against `schemas/pids.py`: known PID, matching
  unit, value inside the J1979 range, plausible timestamp, finite number.
- `fault_codes.ai_explanation` holds the full diagnosis JSON (the `Diagnosis`
  schema in `ai/schemas.py`). **Adding fields is safe; renaming or removing one
  breaks the app.**
- `kb_chunks` (pgvector), `diagnosis_cache` and `kb_meta` belong to the AI
  pipeline and are not tied to users.

---

## 7. The AI pipeline (the core of the product)

All of it lives in `backend/services/llm_service.py` and `backend/rag/`.

### 7.1 Hybrid retrieval

```mermaid
flowchart LR
    Q["Code + vehicle"] --> X["Exact arm<br/>in-memory store<br/>weight 3.0"]
    Q --> V["Vector arm<br/>pgvector cosine<br/>weight 1.0"]
    Q --> F["Full-text arm<br/>Postgres tsvector<br/>weight 1.0"]
    X --> R["Reciprocal rank fusion<br/>top 6"]
    V --> R
    F --> R
    R --> C["REFERENCE MATERIAL [S1]..[S6]"]
```

- The **exact arm** reads `rag/kb/public/obdex_dtc.jsonl` into memory (~0.5 s at
  startup, ~0.3 ms per lookup). It needs no database and no network, so a known
  code is always grounded, even on SQLite or before the KB is ingested.
- The **vector and full-text arms** run on Postgres once `python -m rag.ingest`
  has filled `kb_chunks`; they help free-text questions in chat. They are skipped
  automatically while the table is empty.
- Vector-only hits below `RAG_MIN_SIMILARITY` (0.45) are dropped as noise.
- Vehicle scoping is case-insensitive with make aliases (`VW` → Volkswagen,
  `Mercedes` → Mercedes-Benz); implausible years are ignored rather than used.
- Each fused chunk records which arms found it (`arms`), and every retrieval
  logs chunk ids, arms and duration. Arm weights are `RAG_WEIGHT_*`.

### 7.2 Guards against hallucination

| Guard | What it does |
|---|---|
| Evidence lock | Causes, symptoms, cost and difficulty are copied from the record, overwriting the model's |
| Severity floor | Severity is the higher of the record and the model, never lower |
| Price guard | Any sentence quoting a price that isn't in the material is removed |
| Citation check | Source ids the model invents are dropped; citation text always comes from the record |
| Confidence cap | `medium` needs an exact code match, `high` also needs a vehicle-specific record; otherwise `low` |
| No evidence, no answer | An unknown code gets an honest "not in our database" answer and no model call |
| KB-only fallback | If the AI is down, unconfigured or returns bad JSON, the answer is built from the record alone |
| Input validation | Codes must match `^[PCBU][0-9A-F]{4}$`, so free text can't reach the prompt |
| Evidence fencing | Retrieved text sits inside `<reference_material>` tags and is declared data, not instructions; tags inside a document are neutralised |
| Uncertainty rules | Causes are possibilities to check, never a confirmed fault; no promise that a repair fixes it |
| Safety text | `safety_warning` is set by the service from severity and the record's limp-mode flag, never by the model |

### 7.3 Cost and reliability

- **Diagnosis cache.** Keyed by code + vehicle + prompt version + KB version +
  model + RAG setting. A rescan of the same code on the same car is served in
  ~10 ms. Fallback answers are never cached.
- **Resilience.** Transient provider errors (429, 5xx, timeouts) are retried with
  exponential backoff; after 5 consecutive failures a circuit breaker stops
  calls for 60 s.
- **Prompt version.** Bump `PROMPT_VERSION` whenever a prompt or the diagnosis
  contract changes. It is stamped on every answer and invalidates the cache.
- **Cost guards.** Output is capped (1,200 tokens per diagnosis, 800 per chat
  reply); chat input is bounded (30 messages × 4,000 characters); each user gets
  100 AI diagnoses and 100 chats per day, after which diagnoses fall back to the
  free KB answer and chat returns 429. Token usage is logged per call.

### 7.4 Plans

| | Free | Pro |
|---|---|---|
| Diagnosis | Verified KB record, cited | AI explanation for the exact car, grounded and cited |
| Chat | 402, shows the upgrade screen | AI mechanic |
| AI cost | None | ~$0.0005 per diagnosis (gpt-4o-mini) |

`BETA_ALL_PRO=true` gives everyone Pro (used for the Play closed test). The API
logs a warning at every start while it is on; it must be `false` for launch.

### 7.5 Subscription lifecycle

Pro lasts until Google's `expiryTime`. After the first verification, state
changes arrive three ways, and every one re-reads the subscription from the
Play Developer API (a notification's content is never trusted):

1. **RTDN**: Pub/Sub pushes to `/billing/play/rtdn?token=PLAY_RTDN_TOKEN`.
   Renewed, cancelled (access until expiry), grace period (access continues),
   on hold / paused / expired (access ends), revoked and voided (refund or
   chargeback: access ends immediately), upgrades (`linkedPurchaseToken`).
2. **Lazy re-check**: `GET /billing/plan` re-asks Google, at most hourly, when
   the stored expiry has passed, so a renewal is seen even if a notification
   was lost.
3. **Reconciliation**: `python -m services.entitlements reconcile` re-reads
   every subscription; run it daily as a backstop.

Google being unreachable is a 503 (retryable), never a "payment required", and
never removes Pro from someone who has it. A purchase whose obfuscated account
id belongs to another account is refused.

### 7.6 Measured quality

From `backend/eval/` (dev set: 30 questions, gpt-4o-mini, RAG off vs on):

| Metric | RAG off | RAG on |
|---|---|---|
| Unknown codes handled honestly | 0 / 2 | 2 / 2 |
| Answers citing a source | 0% | 93% (all 28 known codes) |
| Citation precision / retrieval hit rate | — | 100% / 100% |
| Expected facts covered | 0.81 | 0.80 |
| Median latency | 4.3 s | 6.0 s |

After this branch's prompt changes (prompt `2026.12.09-2`, RAG on, judged):
fact coverage 0.83, hallucination rate 0/28 model answers, recall@5 / MRR /
nDCG@5 all 1.0, p50 4.9 s, ~1,620 input + ~300 output tokens per diagnosis
(≈ $0.0004 at gpt-4o-mini prices). The earlier 6.7% "hallucination rate" was
the judge flagging the canned fallback text for unknown codes, not model
output; the harness no longer judges fallbacks.

Held-out set (155 generated items, `eval/questions_heldout.jsonl`): see
`backend/eval/README.md`. On SQLite (exact arm only) retrieval finds 100% of
coded items and 0% of the 45 no-code (symptom/description) items; those need
the Postgres vector and full-text arms, which have not been measured yet.

Run it yourself: `python -m eval.run_eval --label <name> [--rag on] [--judge]`
and `python -m eval.retrieval_eval [--sweep]` (retrieval only, no LLM cost).

---

## 8. Knowledge base

The KB is generated from [OBDex](https://github.com/foerbsnavi/OBDex), a CC0
database where every generic code was rewritten from at least two verified
sources (CARB regulation, manufacturer documents, NHTSA bulletins).

```bash
git clone --depth 1 https://github.com/foerbsnavi/OBDex <dir>
python -m rag.build_kb --obdex-dir <dir>/data/generic   # → kb/public/obdex_dtc.jsonl
python -m rag.ingest --dry-run                          # validate
python -m rag.ingest                                    # embed into pgvector (Postgres only)
```

- Each row stores structured `facts`; the embedded text is rendered from them at
  load time, so each description is stored once (23.6 MB for 9,533 codes).
- Licensed or private material (e.g. make-specific service bulletins) goes in
  `kb/private/`, which is gitignored. Every row needs a `citation` and `license`.
- Costs are quoted in EUR exactly as OBDex gives them; they are never converted.

---

## 9. Security

| Area | Measure |
|---|---|
| Secrets | Outside development/test the API refuses to start with a default or short `JWT_SECRET` or a SQLite database; unknown `ENVIRONMENT` values are rejected |
| Passwords | PBKDF2-SHA256, 200k iterations, per-user salt, constant-time compare; 8-128 characters; unknown-account logins cost the same as wrong passwords |
| Tokens | Signature, algorithm, issuer, `exp`/`iat`/`sub` required; malformed subjects are 401; `token_version` revokes on logout and password change |
| Brute force | Login limited per IP (30 / 15 min) and per account (10 failures / 15 min); registration per IP; password re-checks per user; `X-Forwarded-For` honoured only behind a trusted proxy (last hop). In-process counters: correct for one instance, move to Redis before scaling out |
| Errors | 422s never echo the submitted input; unhandled errors return a generic 500 and are logged with the request id |
| Logs | JSON lines with request ids; tokens, keys and purchase tokens are redacted; query strings are never logged |
| Access | Every vehicle/session query is filtered by the current user; tested cross-user |
| Payments | Pro is granted only after the Play Developer API confirms the subscription; one purchase token per account (race-safe); bound to the buying account; fails closed when unconfigured |
| Transport | HTTPS only in release builds; CORS closed by default (the native app doesn't need it) |
| Prompt input | Fault codes are format-validated; descriptions are length-bounded |
| Account deletion | `DELETE /auth/me` removes the account and all linked data |

Two project skills in `.claude/skills/` support reviews: `insecure-defaults`
(security checklist, Trail of Bits corpus) and `autointel-ai-engineering` (the
AI pipeline's invariants).

---

## 10. Configuration

Set in `backend/.env` locally and in the Render dashboard in production.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./autointel.db` | Neon connection string in production |
| `ENVIRONMENT` | `development` | Anything else enables the startup security checks |
| `JWT_SECRET` | dev value | Must be random, 32+ characters outside development |
| `LLM_PROVIDER` | `openai` | `openai` or `gemini` |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | — / `gpt-4o-mini` | AI provider |
| `RAG_ENABLED` | `false` (`true` on Render) | Ground answers in the KB |
| `PROMPT_VERSION` | `2026.12.09-2` | Bump when prompts change |
| `BETA_ALL_PRO` | `false` (`true` on Render for the closed test) | Everyone gets Pro |
| `PLAY_SERVICE_ACCOUNT_JSON` | empty | Needed to verify purchases |
| `PLAY_RTDN_TOKEN` | empty (generated on Render) | Secret for the RTDN push URL; empty disables it |
| `AUTO_CREATE_SCHEMA` | unset (= on in development/test only) | Use `create_all` instead of requiring Alembic |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE_S` | 5, 5, 280 | Postgres pool (recycled before Neon drops idle connections) |
| `TRUST_PROXY_HEADERS` | `false` (`true` on Render) | Read client IPs from `X-Forwarded-For` |
| `LOGIN_ATTEMPTS_PER_IP`, `LOGIN_ATTEMPTS_PER_EMAIL`, `REGISTER_ATTEMPTS_PER_IP`, `AUTH_RATE_WINDOW_S` | 30, 10, 10, 900 | Auth rate limits |
| `LLM_DAILY_DIAGNOSES_PER_USER`, `LLM_DAILY_CHATS_PER_USER` | 100, 100 | Cost caps (0 disables) |
| `RAG_WEIGHT_EXACT`, `RAG_WEIGHT_VEC`, `RAG_WEIGHT_FTS` | 3, 1, 1 | RRF weights |
| `LOG_FORMAT`, `LOG_LEVEL` | `json`, `INFO` | Logging |
| `PLAY_PRODUCT_IDS` | `autointel_pro_monthly` | Allowed subscription products |
| `CORS_ORIGINS` | empty | Browser origins, if a web client is ever added |
| `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES`, `LLM_BREAKER_*` | 30, 2, 5 / 60 s | Resilience tuning |
| `EMBEDDING_MODEL`, `EMBEDDING_DIM`, `RAG_TOP_K`, `RAG_MIN_SIMILARITY` | gemini-embedding-001, 768, 6, 0.45 | Retrieval tuning |

---

## 11. Running it locally

**Backend**
```bash
cd backend
python -m venv venv && venv\Scripts\activate      # Windows
pip install -r requirements-dev.txt
cp .env.example .env                              # add OPENAI_API_KEY
set RAG_ENABLED=true && uvicorn main:app --reload
python -m pytest tests                            # 209 tests, no keys needed
```

**Mobile on a real phone, against your local backend**
```bash
adb reverse tcp:8000 tcp:8000                     # phone's 127.0.0.1:8000 → your PC
cd mobile
flutter run                                       # defaults to http://127.0.0.1:8000
flutter test                                      # 44 tests
```

**Release builds**
```bash
flutter build appbundle --release --dart-define=API_BASE_URL=https://autointel-api.onrender.com
```

Gotchas on this machine:
- Gradle output is redirected to `C:/autointel-build` (`android/build.gradle`), so
  Flutter reports "couldn't find the .apk" even when the build succeeded. Look there.
- If the project sits in a OneDrive folder, OneDrive can lock `build/`; run
  `flutter test` from a copy outside OneDrive if it fails to delete
  `build\unit_test_assets`.

---

## 12. Deployment

- **Render** builds `backend/` from `main` on every push (`render.yaml`). Free
  instances sleep after 15 minutes idle and take 30–60 s to wake; the app's
  timeouts allow for it.
- **Schema.** Alembic owns it. Render's start command runs `alembic upgrade head`
  and only then starts the server; outside development the API checks the
  database at startup and refuses to start if it is behind the code
  (`python -m database.schema_check` gives the same report by hand). A database
  first built by `create_all` adopts Alembic on its first `upgrade head`; the
  migrations skip what already exists. Roll back one step with
  `alembic downgrade -1`. CI proves upgrade → downgrade → upgrade on Postgres
  with pgvector.
- **Neon** hosts Postgres. Migration `0001` creates the pgvector extension and
  the HNSW and GIN indexes; `rag/bootstrap.sql` remains only for hand-managed
  databases.
- **Subscriptions.** In Play Console → Monetization setup, point Real-time
  Developer Notifications at a Pub/Sub topic whose push subscription targets
  `https://<api>/billing/play/rtdn?token=<PLAY_RTDN_TOKEN>`. Schedule
  `python -m services.entitlements reconcile` daily (Render cron job) as a backstop.
- **Google Play**: see [play-store-launch.md](play-store-launch.md) for the closed
  test, Data safety answers and subscription setup.

---

## 13. Rules the code depends on

If you change the code, keep these true:

1. A diagnosis endpoint never returns 500 because of the AI stack.
2. Facts come from the KB record; the model writes wording only.
3. Never cache a fallback answer.
4. Never grant Pro without verifying the purchase with Google.
5. Bump `PROMPT_VERSION` when prompts or the `Diagnosis` contract change.
5a. Schema changes go through a new Alembic migration; a test diffs the
    migrations against the models.
5b. Writes the app may retry must be idempotent (`client_id` or a unique key).
6. Add fields to `Diagnosis`; never rename or remove them.
7. Measure AI changes with the eval before and after.
8. Real adapter transcripts from car tests become parser tests in `mobile/test/`.

---

## 14. Feature status

| Area | Implemented and tested | Partial | Not started |
|---|---|---|---|
| OBD | Mode 03/04, six live PIDs, CAN/legacy/multi-frame/multi-ECU parsing, command queue, reply validation | Only tested with a scripted fake adapter; no real-car transcript yet | More PIDs (chosen from real car support) |
| Diagnosis | Free (KB) and Pro (grounded AI), evidence lock, cache, fallbacks, safety text | Vehicle-specific evidence: none in the KB, so confidence tops out at `medium` | Agentic multi-tool diagnosis |
| Retrieval | Exact arm everywhere; vector + full-text on Postgres; RRF; per-arm logging | Vector/full-text never measured on an ingested KB | Cross-encoder reranking (benchmark first) |
| Evaluation | Dev (30) + held-out (155) sets, R@K/P@K/MRR/nDCG, p50/p95/p99, tokens/cost, per-arm ablation, weight sweep | Golden answers: tooling exists, nothing reviewed | |
| Auth | Register/login/logout/change password/delete, revocation, rate limits | | Password reset (needs an email provider) |
| Billing | Verify, RTDN, lazy re-check, reconciliation, account binding | Never run against a real Play test track | |
| Sync | Batched, idempotent, persisted sensor uploads | Fault codes need a connection (offline: local KB answer, not synced) | |
| Ops | JSON logs, request ids, CI | | Metrics/tracing backend (logs are OTel-named, no exporter), error monitoring |

## 15. Known gaps and next steps

| Gap | Status |
|---|---|
| Real-car end-to-end test | Not done yet; checklist in [first-car-test.md](first-car-test.md) |
| Render service | Not responding at last check; deploy logs need review |
| Purchase flow on a real Play build | Needs the app on a Play test track and the subscription product |
| `BETA_ALL_PRO` | `true` on Render for the closed test; set `false` before public launch |
| Vehicle-specific data (service bulletins for Japanese imports) | None yet, so confidence tops out at `medium` |
| Manufacturer-specific codes (P1xxx, B1/C1/U1) | Not in OBDex; answered with the honest "not in our database" fallback |
| Local repair prices (e.g. KES) | Not yet; OBDex costs are in EUR |
| Chat screen shows no sources | Backend returns them; UI not built |
| Push notifications | Not started |
| Token storage | `shared_preferences`; move to `flutter_secure_storage` before public launch |
| Rate limits and daily caps | In-process; move to Redis/Postgres before running more than one instance |
| Vehicle sync race | App briefly requests fuel/maintenance with a local id before the server id arrives (recovers, wastes one request) |
| `backend/obd/obd_reader.py` | Legacy desktop prototype, unused by the app |
