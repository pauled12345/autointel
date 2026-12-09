# AutoIntel mobile (Flutter, Android)

Talks to an ELM327 OBD-II adapter over Bluetooth Classic (SPP), reads and
clears fault codes, streams live PIDs, and shows diagnoses from the AutoIntel
backend. Design: [../docs/architecture.md](../docs/architecture.md) §4.

## Run

```bash
flutter pub get
flutter run                     # backend at http://127.0.0.1:8000
adb reverse tcp:8000 tcp:8000   # for a USB-connected phone and a local backend
```

Release builds take the API URL as a build flag:

```bash
flutter build appbundle --release --dart-define=API_BASE_URL=https://autointel-api.onrender.com
```

There is no demo or mock mode in the app. Without an adapter the garage, logs,
chat and account screens still work; diagnostics needs a paired ELM327
(Bluetooth Classic, not BLE-only).

On Windows, build and test from a folder outside OneDrive. Gradle output is
redirected to `C:\autointel-build` for the same reason.

## Tests

```bash
flutter analyze
flutter test        # 44 tests
```

They cover the ELM327 client against a scripted fake adapter (init, echo
stripping, timeouts, command serialisation, late replies), DTC and PID decoding
(validation, error replies, multi-ECU), adapter selection, the diagnosis
dialog, and offline-safe sensor sync. Nothing has been tested on a real car
yet; see [../docs/first-car-test.md](../docs/first-car-test.md).
