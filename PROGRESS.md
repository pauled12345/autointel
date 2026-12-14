# AutoIntel setup progress

Firebase and deploy setup after phases 2-7 were merged into `main`.
Updated after every step. Last update: 2026-12-14.

## Steps

| # | Step | Status |
|---|------|--------|
| 1 | Pull `main` (phases 2-7, PRs #1-#5) | Done: `main` at `ccca82c` |
| 2 | `flutter upgrade` to 3.44+ (`mobile/pubspec.yaml` needs Flutter >=3.44.0, Dart >=3.12.0) | Done: Flutter 3.50.3 / Dart 3.14.3 (was 3.24.5 / Dart 3.5.4) |
| 3 | Install `firebase-tools`, `flutterfire_cli`, `very_good_cli`, `jq` | Done: firebase-tools 15.32.0, flutterfire_cli 1.5.0, very_good_cli 1.8.0, jq (winget). `%LOCALAPPDATA%\Pub\Cache\bin` added to user PATH (open a new terminal) |
| 4 | `firebase login` | Done. The first attempt didn't save; `firebase login --reauth` worked. Project: AutoIntel, ID `autointel-ce49a` (number 950623591017) |
| 5 | `flutterfire configure` in `mobile/` for Android | Done. Android app `1:950623591017:android:2f013eeae01cb6dc0ce0f8` (package `com.autointel.mobile`). Wrote `lib/firebase_options.dart`, `android/app/google-services.json`, `firebase.json`, and added the Google Services Gradle plugin |
| 6 | Add debug SHA-1 and SHA-256 to the Firebase Android app | Keys below. You add them in Firebase > Project settings > Your apps > Android. `gradlew signingReport` fails until Gradle is upgraded, so the keys were read with `keytool` from `~/.android/debug.keystore` (same keystore the debug build uses) |
| 7 | Service account JSON into `FIREBASE_CREDENTIALS_JSON` on Render | You do this in the Firebase and Render dashboards. `.gitignore` now also blocks `*service-account*.json`, `*service_account*.json`, `*serviceAccount*.json` and `*credentials*.json` |
| 8 | `flutter analyze` and tests, fix what breaks | `flutter analyze`: 0 errors, 0 warnings, 32 infos (deprecations). `flutter test`: 83/83 pass. Backend `pytest`: 127/127 pass. Android Gradle upgraded for Flutter 3.50, but the **Android build is blocked**: the disk is full and the NDK is missing (see below) |

Out of scope: M-Pesa and WhatsApp code are not touched.

## Debug signing keys (for Firebase)

- SHA-1: `B2:9E:72:45:DB:47:B2:87:12:DB:06:EC:05:BD:6C:A9:CF:03:A1:11`
- SHA-256: `62:E0:97:1A:3A:1E:5C:00:0F:AE:3D:D3:BC:09:14:CC:7E:42:4F:7F:69:E3:FB:09:7F:A2:10:71:E0:F3:CC:A7`

These come from this PC's debug keystore. Another PC, and the release/Play upload key, will need their own entries.
Google sign-in on a device fails until these are added.

## Next

1. **Free disk space on C:.** It was at 0 GB, which broke the Gradle run.
   Removing the obsolete Gradle 8 caches brought it back to about 3 GB; about 10 GB is needed to build.
   What uses the space (measured 2026-12-14, nothing deleted):

   | Folder | Size |
   |---|---|
   | `AppData\Roaming\BitBrowser` | 71.1 GB |
   | `AppData\Roaming\ixBrowser` | 33.7 GB |
   | `C:\Windows` | 26.3 GB |
   | `AppData\Local` | 28.8 GB |
   | `C:\hiberfil.sys` | 6.3 GB |
   | `.android` (emulator images) | 4.4 GB |

   Clearing old BitBrowser or ixBrowser profiles is the quickest fix. That is your call.
   Running `powercfg /h off` as admin also frees the 6.3 GB hibernation file.
2. **Reinstall the NDK.** `Android\Sdk\ndk\27.0.12077973` is an empty folder. Delete it, then run
   `sdkmanager "ndk;27.0.12077973"`, or install it from Android Studio > SDK Manager > SDK Tools > NDK.
3. **Confirm the Android build.** Run `cd mobile/android && gradlew signingReport`; the debug SHA-1 should match the one above.
   Then `flutter build apk --debug`.
4. **Add the SHA-1 and SHA-256** in Firebase, and put the service account JSON in Render (step 7).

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
- **Android build upgrade for Flutter 3.50:**
  - Gradle 8.13 -> 9.5.0, AGP 8.7.3 -> 9.3.1, Kotlin 2.0.21 -> 2.4.20, google-services 4.3.15 -> 4.6.0.
  - Java/Kotlin target 1.8 -> 17; `kotlinOptions` -> `kotlin { compilerOptions }`.
  - `buildDir` -> `layout.buildDirectory` (output still goes to `C:/autointel-build`).
  - `XmlSlurper` -> `groovy.xml.XmlSlurper` (Gradle 9 ships Groovy 4).
  - `android.newDsl=false` and `android.builtInKotlin=false`, as Flutter's own template sets them.

  Verified as far as configuring `:app`, where it stops on the missing NDK.
- **Analyzer infos to clean up later:**
  - `package:flutter/material.dart` -> `package:material_ui` (deprecated in Flutter 3.47).
  - `withOpacity` -> `withValues`.
  - `DropdownButtonFormField.value` -> `initialValue`.
  - FCM `getToken`/`onTokenRefresh`/`deleteToken` -> `register()`/`onRegistered`/`unregister()`.
- **Untracked file:** `backend/.coverage` is a local test artifact and is not committed.
