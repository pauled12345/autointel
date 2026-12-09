# Google Play launch checklist

Upload file: `C:\autointel-build\autointel-1.0.0-play.aab` (version 1.0.0, code 1,
targets Android 16 / API 36). Rebuild for each new upload with a higher
`version:` build number in `mobile/pubspec.yaml` (e.g. `1.0.0+2`):

```bash
flutter build appbundle --release --dart-define=API_BASE_URL=https://autointel-api.onrender.com
```

**The 14-day clock is the critical path.** A personal developer account must
run a closed test with at least 12 testers opted in for 14 days in a row before
it can apply for production. Do steps 1-4 today.

## 1. Developer account (today)
- [ ] https://play.google.com/console → sign up as **Personal**, pay the $25 fee,
      verify your identity (ID document; can take a few days).
- [ ] Verify the contact phone and email Play asks for.

## 2. Create the app
- [ ] Create app: name **AutoIntel**, default language English, **App**, **Free**
      (free to download; Pro is an in-app subscription).
- [ ] Package name is fixed by the upload: `com.autointel.mobile`.

## 3. Closed test (starts the 14-day clock)
- [ ] Testing → Closed testing → Create track → upload the `.aab`.
- [ ] Testers: create a Google Group (or an email list) with **at least 12
      people** who will stay opted in for 14 days. Recruit 15-20 so drop-outs
      don't stall the clock.
- [ ] Send testers the opt-in link; each must accept it and install from Play.
- [ ] Keep `BETA_ALL_PRO=true` on Render during the test so testers get the AI
      features free.

## 4. App content (required before any release)
- [ ] **Privacy policy URL:**
      `https://github.com/pauled12345/autointel/blob/main/docs/privacy-policy.md`
      (fill in the contact email first).
- [ ] **Account deletion URL:**
      `https://github.com/pauled12345/autointel/blob/main/docs/delete-account.md`
- [ ] **Data safety:** use the answers below.
- [ ] **Content rating:** questionnaire, category "Utility / Productivity". No
      violence, gambling or user-generated content shared with others → rated
      for everyone.
- [ ] **Target audience:** 18+ (drivers). Not designed for children.
- [ ] **Ads:** No ads.
- [ ] **Permissions:** Bluetooth Connect/Scan are used to talk to the OBD-II
      adapter; location only on Android 11 and older, for Bluetooth scanning.

### Data safety answers

| Data type | Collected | Shared | Purpose | Optional? |
|---|---|---|---|---|
| Email address | Yes | No | Account management | Required |
| Name (display name) | Yes | No | Account management | Optional |
| Purchase history (subscription status) | Yes | No | App functionality | Required for Pro |
| App activity: other (fault codes, sensor readings, logs) | Yes | No* | App functionality | Required |

- Data is **encrypted in transit**: Yes.
- Users can **request deletion**: Yes (in app and via the deletion URL).
- Location: **not collected**.
- *Sending fault codes to OpenAI to produce the answer counts as processing by
  a service provider, which Play does not treat as "sharing".

## 5. Subscription product
- [ ] Monetize → Products → Subscriptions → Create:
      **Product ID `autointel_pro_monthly`** (must match exactly), name
      "AutoIntel Pro", one base plan, **auto-renewing monthly**.
- [ ] Price: set in KES (and let Play convert for other countries). Suggestion:
      KES 300-500/month. Your AI cost is about KES 0.07 per Pro diagnosis.
- [ ] Optional: a 7-day free trial offer.

## 6. Let the backend verify purchases
- [ ] Play Console → Setup → **API access** → link a Google Cloud project.
- [ ] In Google Cloud: create a **service account**, create a JSON key.
- [ ] Back in Play Console → Users and permissions → invite the service account
      email → grant **View financial data** and **Manage orders and subscriptions**.
- [ ] Render → autointel-api → Environment → `PLAY_SERVICE_ACCOUNT_JSON` = the
      whole JSON key (paste the file contents).
- [ ] Test: as a licence tester (Setup → License testing, add your Gmail), buy
      Pro in the closed-test build; the Profile screen should show "AutoIntel Pro".

Until step 6 is done, purchases cannot be verified, so the app grants nothing
(the server answers 503 and the purchase stays unacknowledged).

## 6a. Subscription notifications (renewals, cancellations, refunds)
Without this, the server learns about a renewal only when the driver opens the
app after expiry, and never learns about a refund.

- [ ] Google Cloud → Pub/Sub → create topic `autointel-play-rtdn`; grant
      `google-play-developer-notifications@system.gserviceaccount.com` the
      **Pub/Sub Publisher** role on it.
- [ ] Create a **push** subscription on the topic with endpoint
      `https://autointel-api.onrender.com/billing/play/rtdn?token=<PLAY_RTDN_TOKEN>`
      (Render generated `PLAY_RTDN_TOKEN`; copy it from the Environment tab).
- [ ] Play Console → Monetization setup → Real-time developer notifications →
      topic `projects/<project>/topics/autointel-play-rtdn` → **Send test
      notification**. The API log should show `play test notification received`.
- [ ] Render → New → **Cron Job**, same repo and env vars, schedule daily,
      command `cd backend && python -m services.entitlements reconcile`.

## 7. Store listing
- [ ] App icon 512×512 PNG, feature graphic 1024×500.
- [ ] At least 2 phone screenshots (Home, Diagnostics with a code, diagnosis dialog
      with the Verified badge, Paywall).

**Short description (80 chars):**
> Read your car's fault codes and get verified, plain-English fixes.

**Full description:**
> Check engine light on? AutoIntel tells you what it means.
>
> Plug a Bluetooth ELM327 OBD-II adapter into your car and AutoIntel reads the
> fault codes and live engine data, then explains them in plain English: what
> the code means, the likely causes (most likely first), the symptoms, how
> urgent it is, and a repair cost estimate.
>
> Every answer is checked against a database of more than 9,500 verified OBD-II
> fault codes, and shows its source, so you know it isn't made up.
>
> FREE
> • Read and clear fault codes
> • Verified meaning, causes, symptoms and cost for every code
> • Live data: RPM, speed, coolant temperature, engine load, fuel level
> • Garage for multiple cars, maintenance and fuel logs
>
> AUTOINTEL PRO
> • An AI mechanic that explains the fault for your exact make, model and year
> • Ask follow-up questions in chat
> • Uses your live sensor data when explaining a fault
>
> Works with most petrol cars from 2001 and diesels from 2004, including
> Japanese imports. Needs a Bluetooth Classic ELM327 adapter (not BLE-only).
>
> AutoIntel gives guidance, not a guarantee. Have safety-critical faults
> (brakes, steering, overheating) checked by a qualified mechanic.

## 8. Production (day 15+)
- [ ] Dashboard → Apply for production access (answer the questions about
      your testing; Google reviews in about 7 days).
- [ ] **Set `BETA_ALL_PRO=false` on Render when the public release goes live.**
      While it is `true` every account gets Pro free and the API logs a warning
      at each start. Then confirm a new free account gets 402 from `/chat/`.
- [ ] Promote the closed-test release to Production.
