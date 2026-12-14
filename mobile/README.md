# AutoIntel — Mobile (Flutter)

AI-powered vehicle diagnostics app. Connects to an ELM327 OBD-II adapter over
Bluetooth, reads fault codes and live sensor data, and explains them in plain
English.

## Setup

Needs Flutter 3.44 or newer (`flutter upgrade`).

```bash
cd mobile
flutter pub get
dart pub global activate flutterfire_cli
flutterfire configure     # writes lib/firebase_options.dart for your project
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

Until `flutterfire configure` has run, `lib/firebase_options.dart` is a
placeholder and the app shows a "Sign-in is not set up" screen.

In the Firebase console:

1. **Authentication → Sign-in method:** turn on Email/Password and Google.
2. **Authentication → Settings:** turn on email enumeration protection.
3. **Project settings → Your apps → Android:** add the SHA-1 and SHA-256 of your
   debug and release keys (`cd android && ./gradlew signingReport`), or Google
   sign-in fails on Android.

## How sign-in works

- `FirebaseAuthService` signs in with Firebase and hands `ApiService` a fresh ID
  token for every request. If the API answers 401, the app refreshes the token
  once and retries.
- New email accounts get a verification email and wait on the verify screen;
  the API refuses unverified accounts.
- Deleting the account asks for the password again (or Google), because the API
  only deletes after a sign-in from the last 5 minutes.

## Push notifications

The app asks for notification permission once the user has a verified account,
then registers its Firebase Cloud Messaging token with the backend
(`POST /notifications/devices`). The token is removed on sign-out. Pushes arrive
for serious fault codes and for maintenance that is due; while the app is open
they are added straight to the Notifications screen. The switches in Profile are
saved on the server, so they apply on every device.

On Android 13+ the `POST_NOTIFICATIONS` permission is requested at runtime. iOS
also needs an APNs key uploaded in the Firebase console.

## Tests

```bash
flutter test
```

Use `very_good test` or `flutter test`. The suite covers the ELM327 client,
DTC/PID decoding, AI diagnosis parsing, and sign-in: the auth provider, Firebase
service (with `firebase_auth_mocks`), token retry in `ApiService`, and the
sign-in and verify-email screens.
