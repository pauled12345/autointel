# First real-car test

Goal: one car, start to finish. Plug in, read the codes, get a cited diagnosis on
the phone. Everything up to the Bluetooth link is tested offline already; this is
the part only a real car can check.

## Bring

- An Android phone with the release build installed:
  `flutter build apk --dart-define=API_BASE_URL=https://<your-service>.onrender.com`
- An ELM327 **Bluetooth Classic** adapter (the app uses SPP via
  `flutter_bluetooth_serial`; BLE-only adapters will not show up).
- A car built after 2001 (petrol) or 2004 (diesel), ideally one with the check
  engine light on.
- Wake the backend 2 minutes beforehand (open `/health`); the Render free tier
  sleeps after 15 minutes.

## Steps

1. Ignition **ON** (engine running is better), then plug the adapter into the OBD
   port under the dashboard.
2. Pair the adapter in Android Bluetooth settings (PIN is usually `1234` or `0000`).
3. In the app: Connection screen, then pick the adapter. Init now includes the
   protocol search and can take up to 20 seconds.
   - "the car did not answer": ignition is off, or the adapter is a fake that
     doesn't support the car's protocol.
4. Read fault codes. Compare with the dashboard light and, if you can, another
   scanner.
5. Open a code and check: explanation, causes, cost, the **Verified** badge, and
   the OBDex source.
6. Read live data with the engine idling. Sanity check: RPM 600-900, coolant
   80-100 °C once warm, speed 0.

## Record (this is the valuable part)

- **Copy the whole connection log** from the Connection screen into a file under
  `mobile/test/fixtures/` (name it after the car, e.g. `2017-toyota-harrier.txt`).
  Real transcripts become parser tests, and they are the only way to catch the
  next adapter or protocol quirk.
- The `ATDPN` value (the protocol number) and the adapter banner (`ELM327 v1.5`, ...).
- Codes the app showed versus codes the car actually has.
- Time from tapping "read" to seeing the diagnosis.

## Pass

- [ ] Init succeeds within 20 seconds
- [ ] Codes match the car (no invented codes; none missing)
- [ ] Each known code shows a Verified/medium answer with an OBDex source
- [ ] Live RPM and coolant readings are plausible and change with the engine
- [ ] Clearing codes turns the light off (only if you mean to; it also resets
      readiness monitors, so don't do it right before an emissions inspection)
