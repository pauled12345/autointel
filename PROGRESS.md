# AutoIntel setup progress

Firebase and deploy setup after phases 2-7 were merged into `main`.
Updated after every step. Last update: 2026-12-23.

## Steps

| # | Step | Status |
|---|------|--------|
| 1 | Pull `main` (phases 2-7, PRs #1-#5) | Done: `main` at `ccca82c` |
| 2 | `flutter upgrade` to 3.44+ (`mobile/pubspec.yaml` needs Flutter >=3.44.0, Dart >=3.12.0) | Done: Flutter 3.50.3 / Dart 3.14.3 (was 3.24.5 / Dart 3.5.4) |
| 3 | Install `firebase-tools`, `flutterfire_cli`, `very_good_cli`, `jq` | Done: firebase-tools 15.32.0, flutterfire_cli 1.5.0, very_good_cli 1.8.0, jq (winget). `%LOCALAPPDATA%\Pub\Cache\bin` added to user PATH (open a new terminal) |
| 4 | `firebase login` | Done. The first attempt didn't save; `firebase login --reauth` worked. Project: AutoIntel, ID `autointel-ce49a` (number 950623591017) |
| 5 | `flutterfire configure` in `mobile/` for Android | Done. Android app `1:950623591017:android:2f013eeae01cb6dc0ce0f8` (package `com.autointel.mobile`). Wrote `lib/firebase_options.dart`, `android/app/google-services.json`, `firebase.json`, and added the Google Services Gradle plugin |
| 6 | Add debug SHA-1 and SHA-256 to the Firebase Android app | Done: all four fingerprints (debug and release) are in Firebase, and Google sign-in works on the phone (2026-12-18). Keys below |
| 7 | Service account JSON into `FIREBASE_CREDENTIALS_JSON` on Render | Done 2026-12-16; the API is live. You did this in the Firebase and Render dashboards. `.gitignore` now also blocks `*service-account*.json`, `*service_account*.json`, `*serviceAccount*.json` and `*credentials*.json` |
| 8 | `flutter analyze` and tests, fix what breaks | Done. `flutter analyze`: 0 errors, 0 warnings, 32 infos. `flutter test`: 83/83. Backend `pytest`: 127/127. Android debug APK builds on Gradle 9.5 / AGP 9.3.1 (2026-12-16) |

Out of scope: M-Pesa and WhatsApp code are not touched.

## Debug signing keys (for Firebase)

- SHA-1: `B2:9E:72:45:DB:47:B2:87:12:DB:06:EC:05:BD:6C:A9:CF:03:A1:11`
- SHA-256: `62:E0:97:1A:3A:1E:5C:00:0F:AE:3D:D3:BC:09:14:CC:7E:42:4F:7F:69:E3:FB:09:7F:A2:10:71:E0:F3:CC:A7`

Release / Play upload key (`mobile/android/app/autointel-release.jks`, git-ignored):

- SHA-1: `CF:7C:5A:D5:A6:E1:AA:40:3D:B0:96:7C:48:11:E2:D7:07:C7:DF:A8`
- SHA-256: `EE:EF:70:69:3E:FF:37:E7:68:1E:17:A9:86:6D:D9:C9:4B:89:A1:C8:F4:1F:F5:C2:8F:8F:2F:93:3C:44:95:0E`

Add both pairs. Once the app is on Google Play, also add Play's app signing key: Play Console > Setup > App signing.
The debug key is specific to this PC.
Google sign-in on a device fails until these are added.

## Next

1. **Verify the test account:** click the link sent to the test account's inbox, then tap "I've verified" in the app.
2. **Render model setting (before 2027-01-14):** in Render > Environment, set `OPENAI_MODEL=gpt-6-luna` or remove it.
   `gpt-4o-mini` stops working on 2027-01-14. Since 2026-12-25 the app no longer fails with it, but it still retires.
3. **Car test:** drive with the OBD adapter, using the debug APK built 2026-12-25 at 10:57 (already installed on the phone).
   Check: pairing, Run Full Diagnostic, live gauges, the AI explanation, chat history, Service and Fuel logging, and switching cars.
4. **After the car test:** build a new release APK from `main` for the Play closed test.
5. **Clean up later:** the analyzer infos and the built-in Kotlin migration listed below.

## Errors and notes

- **Phone test, 2026-12-25 (S24 Ultra, signed in, against Render):** chat, follow-ups, chat history (list, reopen, new chat, delete), seller questions, Garage, Notifications, Profile, currency picker, licences and the Diagnostics screen all work. Pro shows as active on the main account. Fixed on `fix/phone-test-findings`:
  - An empty Add Vehicle form saved an "Unknown Vehicle, 2026"; the form now asks for make, model and a year from 1900 to next year.
  - Cars could not be deleted at all. New `DELETE /vehicles/{id}` (owner only; scans, codes, readings, service and fuel logs go with it) and a "Delete car" option in each Garage card's menu, with a confirmation.
  - Chat replies showed raw markdown (`**bold**`, `- ` bullets); they now show bold text and bullets.
  - The Log Service and Log Fill-up dialogs said "Cost ($)"; they now name the chosen currency, e.g. "Cost (Ksh)".
  - The date row in those dialogs turned into an empty box when the keyboard scrolled the form (ListTile tileColor painted on the dialog's Material); it now has its own Material.
  - The in-app Terms & Privacy text now mentions saved AI conversations and how to delete them.
  - Test data on the phone: "Claude test car" has a service "Claude app test" and a 35 L fill-up dated 2026-12-25.
  - Tests: backend 290/290, app 126/126.
- **AI accuracy work, 2026-12-25:**
  - **Bug fixed:** every OpenAI call failed with `gpt-4o-mini` ("Unrecognized request argument: reasoning_effort"), so Pro answers fell back to the plain KB text. The client now retries without it and remembers the model.
  - **Safety floor** (`backend/rag/safety.py`): the OBDex import rated all 313 B codes "low", including every airbag fault, plus 40 brake/ABS and 60 lost-communication codes. Airbag, brake-fluid, brake-temperature and ABS faults are now at least "high"; steering, tyre pressure and brake lamps at least "medium". It never lowers a rating.
  - **Chat grounding:** codes typed in a chat message (up to 3) are looked up in the KB, so chat answers about codes are grounded even without the vector index.
  - **Shorter answers:** prompt `2026.12.25-1`. Diagnoses are 2-3 sentences and start with the fault's official name; chat answers lead with the answer, stay under about 120 words, and drop sign-off filler. Chat also covers repair quotes, used-car checks (readiness monitors) and parts sellers.
  - **Eval** (30 questions, gpt-4o-mini, retrieval on): fact coverage 0.821 -> 0.917, citation precision 1.000 both, median latency 6.7 s -> 5.3 s. Chat (10 questions): 133 -> 68 words on average, grounded 0/10 -> 3/10. Results are in `backend/eval/results/`.
  - Tests: `test_rag_accuracy.py` has 124 cases; it fails without the safety floor (14) or the chat grounding (3). Backend 287/287.
- **Chat history, 2026-12-25:** PR #9, live on Render (migration 0005). Backend 162/162, app 112/112.

- **Review fixes and new UI, 2026-12-23:** `ui/modern-redesign` holds `fix/launch-blockers`, `main` (PR #7) and the new UI.
  - `de02e37` fixes all seven smaller items from the review:
    - Chat sends the newest 40 messages, each cut to 4000 characters, so long chats keep working.
    - Home, Maintenance and Fuel follow the selected car, with chips to switch cars.
    - The server stops retrying the AI after 60 s; the app waits 120 s.
    - Prices use a currency picked in Profile (guessed from the phone's region; otherwise plain numbers).
    - The API limits text lengths and rejects negative numbers.
    - On Render, `ENVIRONMENT` defaults to `production`.
    - Pro is cleared on sign-out and account switch.
  - Tests: backend `pytest` 153/153; `flutter test` 107/107; `flutter analyze` 0 errors, 0 warnings, 28 infos.
  - Debug APK built with `API_BASE_URL=https://autointel-api-nh0a.onrender.com` and installed on the S24; it starts without errors.
    The first debug APK of the day had no `API_BASE_URL`, so it pointed at `127.0.0.1`. Always pass it.
  - Test count: the "132" asked about was never a mobile count. Mobile had 100 (now 107); the backend had 133 at `486c3d4`, 138 later, and 153 now.

- **Google sign-in works on the phone (2026-12-18).** The native account picker fix from `09d09a0` is confirmed.
- **Code review and launch fixes, 2026-12-18:** branch `fix/launch-blockers`, 3 commits, not yet pushed.
  - Checked and fine: users can only reach their own data, the diagnosis cache can't be poisoned, billing fails closed, the OBD formulas are correct, and secrets are git-ignored.
  - `486c3d4` **Pro kept after the first month.** The server stored the subscription's expiry once, at purchase or restore, so a paying user dropped to free when the first month ended. Now an expired Play subscription is re-checked with Google, at most once an hour per user. If Google can't be reached, the user stays on free.
  - `5a2274f` **Maintenance reminders are now sent.** No scheduler ran `scripts/send_reminders`. The API now checks every 6 hours while it is awake (`MAINTENANCE_REMINDER_INTERVAL_HOURS`). On Render's free plan the service sleeps, so checks only happen while someone is using it. A daily external cron (see `docs/deploy-render-neon.md`) makes them regular.
  - `3642643` **App:**
    - Failed saves now say so. A car, service or fill-up used to appear in the list even if the server never saved it, then vanish on the next refresh. The dialog now stays open, shows why the save failed, and keeps what was typed.
    - A failed load shows Retry instead of an empty "No vehicles yet". The garage and dashboard show a spinner while the server wakes up.
    - **Clear Codes asks first:** erasing the codes also erases freeze-frame data and readiness checks.
    - Fuel economy no longer counts a fill-up without an odometer reading as driven from 0 km.
  - Tests: backend `pytest` 138/138; `flutter test` 100/100; `flutter analyze` 0 errors, 0 warnings, 35 infos (the same deprecation kinds as before).
  - **Found but not fixed yet (smaller):**
    - Chat stops working after 100 messages in one conversation.
    - Maintenance and Fuel only use the first car.
    - A slow LLM answer can take longer than the app's 75 s timeout.
    - Prices show a hardcoded "$".
    - The API has no length limits on text fields.
    - `ENVIRONMENT` defaults to `development`.
    - A Pro badge can stay after switching accounts on one phone.

- **Stuck checkout:** a `git checkout main` in the VS Code terminal held `.git/index.lock` for about 13 minutes.
  It left three files deleted in the working tree of `fix/production-readiness`:
  - `.github/workflows/ci.yml`
  - `backend/.coveragerc`
  - `backend/alembic/versions/0002_integrity_and_billing.py`

  All three are committed on that branch, so nothing was lost. The deletions are kept in
  `git stash` ("3 deletions left by interrupted checkout"). Drop that stash after confirming
  the branch is fine.
- **Old branch:** `fix/production-readiness` (8 commits, up to `ce7da5f`) was pushed to GitHub on 2026-12-23 as a backup. It is not on `main` and has no PR.
  Its migration `0002_integrity_and_billing` conflicts by number with
  `main`'s `0002_entitlements_and_auth_identities`. Reconcile before merging it.
- **Flutter SDK checkout:** it showed 33 commits ahead of `origin/stable`. They were Flutter's own
  3.24.x release cherry-picks, not local work, so it was safe to upgrade.
- **Claude Code plugins:** dart-flutter, vgv-ai-flutter-plugin, firebase (one copy), frontend-design and engineering
  are all installed through claude.ai sync and loaded. Their MCP servers had failed to connect before the Dart upgrade.
- **Android build upgrade for Flutter 3.50:**
  - Gradle 8.13 -> 9.5.0, AGP 8.7.3 -> 9.3.1, Kotlin 2.0.21 -> 2.4.20, google-services 4.3.15 -> 4.6.0.
  - Java/Kotlin target 1.8 -> 17; `kotlinOptions` -> `kotlin { compilerOptions }`.
  - `buildDir` -> `layout.buildDirectory` (output still goes to `C:/autointel-build`).
  - `XmlSlurper` -> `groovy.xml.XmlSlurper` (Gradle 9 ships Groovy 4).
  - `android.newDsl=false` and `android.builtInKotlin=false`, as Flutter's own template sets them.

  Verified as far as configuring `:app`, where it stops on the missing NDK.
- **Render health check, 2026-12-16:** `https://autointel-api.onrender.com/health` and `/health/db` time out after 60-150 s.
  The connection reaches Render, but the app never replies.
  With `ENVIRONMENT=production` the API refuses to start unless `FIREBASE_CREDENTIALS_JSON` is set:
  `ValidationError: FIREBASE_CREDENTIALS_JSON ... is required`.
  Reproduced locally. With a key present, the app imports fine, so the missing key is the most likely cause.
  Migration 0001 already skips existing tables, so the Neon database is not the problem.
  Confirm in Render > autointel-api > Logs.
- **Phone test, 2026-12-16 (Samsung SM-S928B over wireless adb):**
  - Release APK built with `API_BASE_URL=https://autointel-api-nh0a.onrender.com` installed over the old app; local data kept.
  - Email sign-up works. The test account was created and Firebase sent the verification link.
- **Live API end-to-end test, 2026-12-16** (test account, Firebase email sign-in): 20/20 pass.
  - Auth: requests without a token get 401.
  - Profile, plan and usage all return 200.
  - Vehicles: add, list and get work.
  - Service log and fuel log: add and list work.
  - Diagnostics: start a session; diagnose P0171 (severity medium, explanation returned); invalid code "ZZZ" rejected with 422; list codes; send a sensor reading; end the session.
  - Notifications: settings and inbox load.
  - Chat on the free plan returns 402 (upgrade screen).
  - Side effect: a vehicle named "Claude test car" (2012 Fielder) with one service and one fuel log was added to the test account.
- **Pro for the test account:** the plan is `free` (`BETA_ALL_PRO` is not set on this Render service).
  Granting Pro to this one account needs a row in Neon's `entitlements` table (`source = 'manual'`); the SQL is in the chat.
- **Google sign-in failed:** "Unable to process request due to missing initial state".
  The cause was `signInWithProvider`, which runs Google sign-in in a browser tab that can lose its state partway through.
  The fix is native sign-in with `google_sign_in` 7.2 (Credential Manager account picker) plus `signInWithCredential`, in `lib/services/google_id_token_source.dart`.
  Re-authentication for account deletion uses the same flow, and every sign-out path also signs out of Google.
  `google-services.json` was re-downloaded after the four SHA fingerprints were added, so it now has the Android OAuth clients.
  4 new tests; 87/87 pass.
- **Render API is live (2026-12-16):** the real URL is `https://autointel-api-nh0a.onrender.com`, not `autointel-api.onrender.com`.
  `/health` returns `{"status":"ok"}` and `/health/db` returns `{"status":"ok","db":"ok"}`.
  The Start Command is now `sh start.sh`, so migrations run on every deploy. A first attempt left `start.sh:app --host ...`, which failed with "cannot open start.sh:app".
  Build the app with `--dart-define=API_BASE_URL=https://autointel-api-nh0a.onrender.com`. Docs are updated to this URL.
- **Render start command was wrong (fixed):** the deploy log shows `Running 'uvicorn main:app --host 0.0.0.0 --port $PORT'`.
  `render.yaml` says `sh start.sh`, so the service was set up by hand and ignores the Blueprint.
  As a result `alembic upgrade head` never runs, and the phase 2-7 tables (entitlements, auth identities, AI usage, notifications) are missing.
  Fix: Render > autointel-api > Settings > Start Command -> `sh start.sh`.
  After the 2026-12-16 deploy, `/health` still timed out after 120 s.
- **Disk full, resolved 2026-12-16:**
  - Deleted 842 BitBrowser profiles unused for 180+ days (60.9 GB). The 28 profiles used more recently were kept.
  - The NDK 27.0.12077973 folder held only a failed-install marker. Reinstalled it from Google's zip (`sdkmanager` stalled at 0 bytes).
  - About 60 GB is now free.
- **`flutter build apk` reports "failed to produce an .apk file":** this is expected. Gradle builds the APK into `C:\autointel-build\app\outputs\flutter-apk\`
  because of the redirect in `android/build.gradle`, and the Flutter tool only looks in `mobile\build`. Take the APK from `C:\autointel-build`.
  For `flutter run`, use `adb install` on that file.
- **Future Kotlin break:** Flutter warns that the app (`kotlin-android`) and `shared_preferences_android` still apply the Kotlin Gradle Plugin.
  A future Flutter version will need a migration to built-in Kotlin. It works today.
- **Analyzer infos to clean up later:**
  - `package:flutter/material.dart` -> `package:material_ui` (deprecated in Flutter 3.47).
  - `withOpacity` -> `withValues`.
  - `DropdownButtonFormField.value` -> `initialValue`.
  - FCM `getToken`/`onTokenRefresh`/`deleteToken` -> `register()`/`onRegistered`/`unregister()`.
- **Untracked file:** `backend/.coverage` is a local test artifact and is not committed.
