# AutoIntel setup progress

Firebase and deploy setup after phases 2-7 were merged into `main`.
Updated after every step. Last update: 2026-12-14.

## Steps

| # | Step | Status |
|---|------|--------|
| 1 | Pull `main` (phases 2-7, PRs #1-#5) | Done: `main` at `ccca82c` |
| 2 | `flutter upgrade` to 3.44+ (`mobile/pubspec.yaml` needs Flutter >=3.44.0, Dart >=3.12.0) | Done: Flutter 3.50.3 / Dart 3.14.3 (was 3.24.5 / Dart 3.5.4) |
| 3 | Install `firebase-tools`, `flutterfire_cli`, `very_good_cli`, `jq` | Done: firebase-tools 15.32.0, flutterfire_cli 1.5.0, very_good_cli 1.8.0, jq (winget). `%LOCALAPPDATA%\Pub\Cache\bin` added to user PATH (open a new terminal) |
| 4 | `firebase login` | Waiting: run `firebase login` in your own terminal |
| 5 | `flutterfire configure` in `mobile/` for Android | Not started (needs the Firebase project ID) |
| 6 | Add debug SHA-1 and SHA-256 to the Firebase Android app | Not started |
| 7 | Service account JSON into `FIREBASE_CREDENTIALS_JSON` on Render | You do this in the Firebase and Render dashboards. `.gitignore` now also blocks `*service-account*.json`, `*service_account*.json`, `*serviceAccount*.json` and `*credentials*.json` |
| 8 | `flutter analyze` and tests, fix what breaks | Not started |

Out of scope: M-Pesa and WhatsApp code are not touched.

## Next

Run `firebase login` in your own terminal. Then `firebase projects:list` to find the project ID,
and `flutterfire configure` in `mobile/` (Android only).

## Errors and notes

- **Stuck checkout:** a `git checkout main` in the VS Code terminal held `.git/index.lock` for about 13 minutes.
  It left three files deleted in the working tree of `fix/production-readiness`:
  - `.github/workflows/ci.yml`
  - `backend/.coveragerc`
  - `backend/alembic/versions/0002_integrity_and_billing.py`

  All three are committed on that branch, so nothing was lost. The deletions are kept in
  `git stash` ("3 deletions left by interrupted checkout"). Drop that stash after confirming
  the branch is fine.
- **Unpushed branch:** `fix/production-readiness` (8 commits, up to `ce7da5f`) is still local-only and not on `main`.
  Its migration `0002_integrity_and_billing` conflicts by number with
  `main`'s `0002_entitlements_and_auth_identities`. Reconcile before merging it.
- **Flutter SDK checkout:** it showed 33 commits ahead of `origin/stable`. They were Flutter's own
  3.24.x release cherry-picks, not local work, so it was safe to upgrade.
- **Claude Code plugins:** dart-flutter, vgv-ai-flutter-plugin, firebase (one copy), frontend-design and engineering
  are all installed through claude.ai sync and loaded. Their MCP servers had failed to connect before the Dart upgrade.
- **Untracked file:** `backend/.coverage` is a local test artifact and is not committed.
