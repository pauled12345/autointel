# AutoIntel setup progress

Firebase and deploy setup after phases 2-7 were merged into `main`.
Updated after every step. Last update: 2026-12-14.

## Steps

| # | Step | Status |
|---|------|--------|
| 1 | Pull `main` (phases 2-7, PRs #1-#5) | Done: `main` at `ccca82c` |
| 2 | `flutter upgrade` to 3.44+ (`mobile/pubspec.yaml` needs Flutter >=3.44.0, Dart >=3.12.0) | In progress: was 3.24.5 / Dart 3.5.4 |
| 3 | Install `firebase-tools` and `flutterfire_cli` | firebase-tools 15.32.0 already installed; flutterfire_cli not yet |
| 4 | `firebase login` | Not started (interactive: run it yourself) |
| 5 | `flutterfire configure` in `mobile/` for Android | Not started (needs the Firebase project ID) |
| 6 | Add debug SHA-1 and SHA-256 to the Firebase Android app | Not started |
| 7 | Service account JSON into `FIREBASE_CREDENTIALS_JSON` on Render | Not started (done in the Render dashboard, never committed) |

Out of scope: M-Pesa and WhatsApp code are not touched.

## Next

Finish the Flutter upgrade, then install `flutterfire_cli`
(`dart pub global activate flutterfire_cli`).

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
- **Untracked file:** `backend/.coverage` is a local test artifact and is not committed.
