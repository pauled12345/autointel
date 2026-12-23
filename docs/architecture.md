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
    App -- "HTTPS + Firebase ID token" --> API["FastAPI backend<br/>(Render)"]
    API --> DB[("Postgres<br/>(Neon)")]
    API --> KB["OBDex knowledge base<br/>9,533 codes, bundled"]
    API -- "Pro only" --> LLM["OpenAI<br/>gpt-6-luna"]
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
| Auth | Firebase Authentication (email/password with verification, Google) | API verifies the ID token with firebase-admin |
| Database | PostgreSQL on Neon (SQLite locally) | pgvector for embeddings |
| AI | OpenAI `gpt-6-luna`, reasoning effort `none` (Gemini also supported) | Structured JSON output |
| Embeddings | Gemini `gemini-embedding-001`, 768 dims | Only for vector search |
| Knowledge base | OBDex (CC0, public domain) | 9,533 generic codes, cited per code |
| Hosting | Render (web service), Neon (database) | Blueprint in `render.yaml` |
| Tests | pytest (60 tests), flutter_test (22 tests) | Offline, no keys needed |

---

## 3. Repository map

```
AutoIntel/
├── backend/
│   ├── main.py              # FastAPI app, CORS, startup (tables, pgvector)
│   ├── routes/              # HTTP endpoints (see section 6)
│   ├── services/
│   │   ├── llm_service.py   # The diagnosis pipeline: retrieve → prompt → lock → cache
│   │   ├── entitlements.py  # Free vs Pro, Google Play purchase verification
│   │   ├── firebase_service.py # Verifies Firebase ID tokens, revokes, deletes
│   │   └── auth_service.py  # get_current_user: token → local user row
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
│   ├── schemas/             # Pydantic request/response models
│   ├── eval/                # 30-question evaluation harness + results
│   └── tests/               # pytest suite
├── mobile/lib/
│   ├── screens/             # UI (diagnostics, garage, chat, paywall, ...)
│   ├── providers/           # State (auth, vehicles, notifications)
│   ├── services/
│   │   ├── obd/             # Transport, ELM327 client, DTC/PID parsers, adapter picker
│   │   ├── api_service.dart # Backend client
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
- **Late replies.** A reply that arrives after its command timed out is discarded
  instead of being handed to the next command.
- **Clone adapters.** Non-ASCII bytes at power-up are tolerated instead of
  crashing the stream.
- **Choosing the adapter.** Phones have many paired devices. The app uses the
  adapter that last worked, else the only device whose name looks like an
  adapter (`OBD`, `ELM`, `V-LINK`, …), else asks the user.

`ObdTransport` is an interface, which is how the whole stack is unit-tested with
a scripted fake adapter (`mobile/test/elm327_client_test.dart`).

### Auth and billing on the device

- Firebase keeps the session on the device. `ApiService` asks
  `FirebaseAuthService` for a fresh ID token on each request and, on a 401,
  refreshes it once and retries.
- Email/password accounts wait on the verify-email screen until the link is
  clicked; the API refuses unverified accounts.
- `BillingService` buys through Google Play, sends the purchase token to the
  server, and **acknowledges the purchase only after the server has verified it**.
  If verification fails, Play redelivers the purchase on the next launch.
- Release builds allow HTTPS only; plain HTTP is permitted just for
  `127.0.0.1`, `localhost` and `10.0.2.2` (`res/xml/network_security_config.xml`).

---

## 6. Backend API

All endpoints except `/health` need `Authorization: Bearer <Firebase ID token>`.
The first request from a new account creates its local user row. Every query is
scoped to the signed-in user.

| Method | Path | Purpose |
|---|---|---|
| GET / PATCH | `/auth/me` | The signed-in profile / change the display name |
| POST | `/auth/sign-out-everywhere` | Revoke the account's sessions on every device |
| DELETE | `/auth/me` | Delete the account, its data and its Firebase user (needs a sign-in from the last 5 minutes) |
| GET / POST | `/vehicles/` | List / add vehicles |
| GET | `/vehicles/{id}` | One vehicle |
| POST | `/diagnostics/sessions` | Start a diagnostic session for a vehicle |
| POST | `/diagnostics/sessions/{id}/end` | End it |
| POST | `/diagnostics/fault-codes` | Report a code; returns the stored diagnosis |
| GET | `/diagnostics/sessions/{id}/fault-codes` | Codes and diagnoses for a session |
| POST | `/diagnostics/sensor-readings` | Store a live reading |
| POST | `/chat/` | AI mechanic chat (Pro; free users get 402) |
| GET | `/billing/plan` | `free` or `pro` |
| POST | `/billing/play/verify` | Verify a Google Play subscription |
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

- IDs are UUIDs, so the app can create records offline before syncing.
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

### 7.3 Cost and reliability

- **Diagnosis cache.** Keyed by code + vehicle + prompt version + KB version +
  model + RAG setting. A rescan of the same code on the same car is served in
  ~10 ms. Fallback answers are never cached.
- **Resilience.** Transient provider errors (429, 5xx, timeouts) are retried with
  exponential backoff; after 5 consecutive failures a circuit breaker stops
  calls for 60 s.
- **Prompt version.** Bump `PROMPT_VERSION` whenever a prompt or the diagnosis
  contract changes. It is stamped on every answer and invalidates the cache.

### 7.4 Plans

| | Free | Pro |
|---|---|---|
| Diagnosis | Verified KB record, cited | AI explanation for the exact car, grounded and cited |
| Chat | 402, shows the upgrade screen | AI mechanic |
| AI cost | None | ~$0.0005 per diagnosis (gpt-4o-mini) |

`BETA_ALL_PRO=true` gives everyone Pro (used for the Play closed test).

### 7.5 Measured quality

From `backend/eval/` (30 questions, gpt-4o-mini, RAG off vs on):

| Metric | RAG off | RAG on |
|---|---|---|
| Unknown codes handled honestly | 0 / 2 | 2 / 2 |
| Answers citing a source | 0% | 93% (all 28 known codes) |
| Citation precision / retrieval hit rate | — | 100% / 100% |
| Expected facts covered | 0.81 | 0.80 |
| Median latency | 4.3 s | 6.0 s |

Run it yourself: `python -m eval.run_eval --label <name> [--rag on] [--judge]`.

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
| Secrets | The API refuses to start outside development with a default or short `JWT_SECRET`, or with `AUTH_DISABLED` |
| Passwords | PBKDF2-SHA256, 200k iterations, per-user salt, constant-time compare |
| Access | Every vehicle/session query is filtered by the current user; tested cross-user |
| Payments | Pro is granted only after the Play Developer API confirms the subscription; one purchase token per account; fails closed when unconfigured |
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
| `OPENAI_API_KEY` / `OPENAI_MODEL` | — / `gpt-6-luna` | AI provider. gpt-4o-mini and GPT-4.1 stop working on 2027-01-14 |
| `OPENAI_REASONING_EFFORT` | `none` | Reasoning effort for GPT-6 models; empty for older models |
| `RAG_ENABLED` | `false` (`true` on Render) | Ground answers in the KB |
| `PROMPT_VERSION` | `2026.12.09-1` | Bump when prompts change |
| `BETA_ALL_PRO` | `false` (`true` on Render for the closed test) | Everyone gets Pro |
| `PLAY_SERVICE_ACCOUNT_JSON` | empty | Needed to verify purchases |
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
python -m pytest tests                            # 60 tests, no keys needed
```

**Mobile on a real phone, against your local backend**
```bash
adb reverse tcp:8000 tcp:8000                     # phone's 127.0.0.1:8000 → your PC
cd mobile
flutter run                                       # defaults to http://127.0.0.1:8000
flutter test                                      # 22 tests
```

**Release builds**
```bash
flutter build appbundle --release --dart-define=API_BASE_URL=https://autointel-api-nh0a.onrender.com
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
- **Neon** hosts Postgres. Run `backend/rag/bootstrap.sql` once for the vector and
  full-text indexes; the API itself boots even if pgvector is unavailable.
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
6. Add fields to `Diagnosis`; never rename or remove them.
7. Measure AI changes with the eval before and after.
8. Real adapter transcripts from car tests become parser tests in `mobile/test/`.

---

## 14. Known gaps and next steps

| Gap | Status |
|---|---|
| Real-car end-to-end test | Not done yet; checklist in [first-car-test.md](first-car-test.md) |
| Render service | Not responding at last check; deploy logs need review |
| Purchase flow on a real Play build | Needs the app on a Play test track and the subscription product |
| Vehicle-specific data (service bulletins for Japanese imports) | None yet, so confidence tops out at `medium` |
| Local repair prices (e.g. KES) | Not yet; OBDex costs are in EUR |
| Chat screen shows no sources | Backend returns them; UI not built |
| Push notifications | Built (fault alerts, maintenance reminders); reminders need a daily scheduled run of `scripts/send_reminders.py` |
| Token storage | `shared_preferences`; move to `flutter_secure_storage` before public launch |
| Vehicle sync race | App briefly requests fuel/maintenance with a local id before the server id arrives (recovers, wastes one request) |
| `backend/obd/obd_reader.py`, `services/firebase_service.py` | Legacy, unused |
