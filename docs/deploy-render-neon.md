# Deploying AutoIntel: Render + Neon

Stable HTTPS URL for the backend, with Neon as the Postgres database.

## 1. Neon (database)

1. Create a project at https://console.neon.tech.
2. Open **Connect** and copy the connection string. It looks like:
   `postgresql://user:password@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require`
3. Keep it for step 2 — this becomes `DATABASE_URL` on Render.

Run the schema migration once you have the connection string (from `backend/`):

```bash
DATABASE_URL="postgresql://..." alembic upgrade head
```

Startup also calls `Base.metadata.create_all()` as a local-dev fallback, but
deployments should use Alembic. Running the baseline on a database that already
has tables is safe: it skips tables that exist.

## 2. Render (backend)

Option A — Blueprint (recommended):
1. Push `render.yaml` (repo root) to GitHub.
2. Render Dashboard → **New** → **Blueprint** → pick the AutoIntel repo.
3. When prompted, set `DATABASE_URL` to the Neon string, `OPENAI_API_KEY`, and
   `FIREBASE_CREDENTIALS_JSON` (paste the whole Firebase service account JSON).
4. Deploy. The URL will be `https://autointel-api.onrender.com` (or similar).

Option B — Manual web service:
1. Render Dashboard → **New** → **Web Service** → connect the repo.
2. Root Directory: `backend`
3. Runtime: Python 3.12
4. Build Command: `pip install -r requirements.txt`
5. Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
6. Env vars: `DATABASE_URL`, `OPENAI_API_KEY`, `FIREBASE_CREDENTIALS_JSON`
   (the whole service account JSON), `LLM_PROVIDER=openai`.

## 3. Point the app at Render

Build with the URL passed as a build flag (no hard-coded IP):

```powershell
cd C:\Users\paul\OneDrive\Desktop\AutoIntel\mobile
flutter build apk --dart-define=API_BASE_URL=https://autointel-api.onrender.com
adb install -r C:\autointel-build\app\outputs\flutter-apk\app-release.apk
```

Note: this project redirects Gradle output to `C:\autointel-build` (see
`mobile/android/build.gradle`) to avoid OneDrive corruption, so install the APK
from that path with `adb install` — `flutter run` may report it "couldn't find"
the APK even though the build succeeded.

## Notes

- **Free tier sleeps**: Render's free web service sleeps after ~15 min idle; the
  first request after that takes ~50s. Warm it up before a demo by opening
  `https://<service>.onrender.com/health`.
- `/health` should return `{"status":"ok"}`.
- **Knowledge base**: run `backend/rag/bootstrap.sql` once against Neon to add
  the pgvector HNSW index and the full-text GIN index, then from `backend/` run
  `python -m rag.ingest` with `GEMINI_API_KEY` set. Retrieval only activates when
  `RAG_ENABLED=true`.
- CORS is currently `allow_origins=["*"]` — fine for the demo, tighten later.
- **Maintenance reminders**: push reminders are sent by `python -m scripts.send_reminders`
  (run from `backend/`). Run it once a day with a Render Cron Job or any other
  scheduler, using the same environment variables as the web service. Fault alerts
  need nothing extra: they are sent when a scan finds a high or critical code.
