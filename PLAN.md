# Project Plan: Home Assistant Integration for IT'S MY DOG (IoT Venture)

**Status:** `0.1.0-alpha.8` (Early Development / Active Testing) — Standalone API Client, HA Marketplace Integration & Offline Tests Implemented  
**Last Updated:** 2026-12-26

---

## 1. Background & End Goal

- **Hardware / Service Transition:** The **Fressnapf GPS Tracker** (hardware & backend built by **IoT Venture GmbH**, Darmstadt) has been discontinued by Fressnapf. Existing trackers can be migrated directly to IoT Venture's own brand **IT'S MY DOG (IMD)** (`https://www.itsmydog.com/fressnapf-tracker-umziehen/`).
- **End Goal:** Integrate the IT'S MY DOG service into **Home Assistant** to support automations, triggers, controls, and history tracking — going beyond the limited legacy `fressnapf_tracker` integration.

---

## 2. What Is Already Available (Research Findings)

### 2.1 Critical API Discovery (`https://platform.iot-venture.com/docs`)

Inspecting the Swagger UI at `https://platform.iot-venture.com/docs` revealed **three** publicly downloadable OpenAPI specifications on `platform.iot-venture.com`:

| Spec File | API Title | Scope / Relevance | Status |
|---|---|---|---|
| `/docs/api_phone_v2.yaml` | **Phone API V2** (100 paths) | Primarily IoT Venture's **e-bike / vehicle** platform (leasing contracts, bike sale auctions, Laka insurance, crash service, motor/firmware lock, SMS auth). **Not** the pet tracker API. | HTTP 200 |
| `/docs/api_web_v1.yaml` | **WEB API V1** | B2B fleet operator / partner API (requires partnership with `info@iot-venture.com`). | HTTP 200 |
| `/docs/api_pet_tracker_v3.yaml` | **Pet Tracker API V3** (24 paths / 40 operations) | **Purpose-built pet tracker API for IT'S MY DOG & Fressnapf migration.** | **HTTP 200 & Live!** |

### 2.2 Live Connectivity & `app_brand` Probe Results (Unauthenticated)

Non-intrusive probes against `https://platform.iot-venture.com` confirmed:
- `GET /api/pet_tracker/v3/devices` → `HTTP 401` (`www-authenticate: Token realm="Application"`) — **API v3 is live on `platform.iot-venture.com`.**
- `POST /api/pet_tracker/v3/magic_link_authentications` with empty email confirmed valid `app_brand` identifiers (`HTTP 422` validation error vs. `HTTP 404` unknown brand):
  - ✅ `its_my_dog` (and `ITS_MY_DOG` — case-insensitive) → **Valid**
  - ✅ `fressnapf` → **Valid**
  - ❌ `itsmydog`, `its-my-dog`, `imd`, `pet_tracker`, `iot_venture` → `HTTP 404`

### 2.3 Full Capability Map of `Pet Tracker API V3`

Base URL: `https://platform.iot-venture.com`  
Auth header: `Authorization: Token token=<USER_ACCESS_TOKEN>`

| Domain | Endpoints | Key Data / Capabilities |
|---|---|---|
| **Auth / Session** | `POST /api/pet_tracker/v3/magic_link_authentications`<br>`GET /api/pet_tracker/v3/magic_link_authentications/check_user_token`<br>`PATCH /api/pet_tracker/v3/token` | Passwordless **Magic Link** email auth (`email` + `app_brand: "its_my_dog"`), returns `polling_token`, then poll `check_user_token` until `token_valid: true` yields `access_token`. |
| **User** | `GET/PATCH/DELETE /api/pet_tracker/v3/user` | User profile (`id`, `email`, `firstname`, `lastname`), measurement system, global geofence & critical alert notification toggles. |
| **Devices** | `GET/POST /api/pet_tracker/v3/devices`<br>`GET/PATCH/DELETE /api/pet_tracker/v3/devices/{serialnumber}`<br>`PUT .../icon`, `POST .../migration` | Serial number, name, icon, `generation`, `type`, `continuous_servicebookings_until`, `open_ended`, capability `features` (`flash_light`, `energy_saving_mode`, `geofence`, `flexible_live_tracking`, `pet_activity`), `live_tracking_durations`, `movement_sending_interval` (`base`, `live_tracking`, `energy_saving`), `migration` status. |
| **Device Status** | `GET /api/pet_tracker/v3/devices/{sn}/status` | `battery` (%), `charging` (bool), `last_seen_at`, `offline` (bool), `energy_saving` (`enabled`, `ends_at`), `live_tracking` (`enabled`, `ends_at`), `transmission_mode` (`special`, `no_service`, `live_tracking`, `energy_saving`, `base`), `led_activatable`, `flashlight_enabled`. |
| **Device Controls** | `POST/DELETE .../flashlight`<br>`POST/DELETE .../live_tracking` (optional `minutes`)<br>`POST/DELETE .../energy_saving` | Turn flashlight on/off; enable/disable live tracking (supports duration or indefinite if device allows); enable/disable energy saving mode. |
| **Positions** | `GET /api/pet_tracker/v3/devices/{sn}/positions?from=...` | Up to 24 hours of GPS fixes: `lat`, `lng`, `h_pos_error` (accuracy), `sampled_at`, `received_at`. |
| **Activity & Goals** | `GET .../activity_days?from=...&to=...&time_zone=...`<br>`GET/PUT .../movement_goal?time_zone=...` | Daily `movement_minutes`, `movement_goal_minutes`, `goal_reached`, `intensity_ratio`, `intensity_baseline_days`, `intensity_scale` (up to 28 days); get/set daily goal (15–180 min in steps of 5) + `suggested_minutes`. |
| **Trips (Walks)** | `GET .../trips?from=...` (up to 4 weeks)<br>`GET .../trips/{id}` | Trip summaries (`id`, `distance`, `average_speed`, `duration_s`, `started_at`, `ended_at`) + detailed trip `datapoints` (`lat`, `lng`, `sampled_at`, `received_at`, `battery`). |
| **Fences (Safe Zones)** | `GET/POST .../fences`<br>`GET/PATCH/DELETE .../fences/{id}`<br>`PATCH .../fences/{fence_id}/notification_setting` | Circular geofences (`name`, `lat`, `lng`, `radius`, `direction`: `outgoing`/`ingoing`/`both`) and per-user notification settings (`notifications`, `critical`). |
| **Pet Profile & Weight** | `GET/POST/PUT/DELETE .../pet_profile`<br>`GET/POST .../pet_profile/weight_entries`<br>`DELETE .../pet_profile/weight_entries/{id}` | Pet metadata (`birthday`, `gender`, `breed`, `is_hybrid`, `is_spayed`, `feed`, `uses_special_feed`, `weight`) and timestamped weight history (`value`, `unit`: `kg`/`lbs`, `measured_at`). |

### 2.4 Comparison With Existing HA `fressnapf_tracker` Integration

The official Home Assistant integration `fressnapf_tracker` (introduced in HA 2026.1, Bronze quality, maintained by `@eifinger`, backed by PyPI package `fressnapftracker==0.3.1`) provides:
- **Auth:** SMS code or Email+Password Magic Link (using HA `async_show_progress` while polling for Magic Link click — a great reference pattern for our config flow!).
- **Polling:** Fixed 15-minute `DataUpdateCoordinator` (`cloud_polling`).
- **Entities (8 total):** `device_tracker`, `battery`, `charging`, `flashlight`, `sleep_mode`, `last_seen`, `seen_recently`, `subscription_end`.

**What IT'S MY DOG (`Pet Tracker API V3`) unlocks beyond legacy `fressnapf_tracker`:**
- **Live Tracking control** (`switch` / `select` for duration or indefinite) + `ends_at` timestamp
- **Energy Saving mode** (`switch`) + `transmission_mode` sensor (`base` / `energy_saving` / `live_tracking` / `no_service` / `special`)
- **Offline / Online status** + `led_activatable` + GPS accuracy (`h_pos_error`) + 24h position history
- **Daily Activity & Wellbeing:** today's `movement_minutes`, `movement_goal` (`number` entity, 15–180 min), `goal_reached` (`binary_sensor`), `intensity_ratio`, `suggested_minutes`
- **Walks / Trips:** latest walk distance, duration, average speed, timestamps (and potential trip history/events)
- **Safety Zones / Fences:** view/manage fences and mute/unmute notifications from HA
- **Pet Profile & Weight:** latest pet weight sensor + ability to log new weight entries

---

## 3. Verification Status (Open vs. Resolved Questions)

1. **Magic Link Login for Existing Users:** ✅ **RESOLVED** — Works cleanly for existing IT'S MY DOG accounts via `POST /api/pet_tracker/v3/magic_link_authentications` with `app_brand: "its_my_dog"` → email click → `GET /check_user_token` → `access_token`.
2. **Multi-Session Behavior:** ✅ **RESOLVED** — Confirmed! The IT'S MY DOG mobile app stayed logged in after authenticating via Magic Link in the API (multiple concurrent sessions are supported).
3. **Token Lifetime & Expiration:** ⏳ **OBSERVE OVER TIME** — No refresh endpoint or `expires_at` returned; appears to be a long-lived Rails `UserToken`. Integration will trigger HA Reauth flow automatically on `HTTP 401`.
4. **Live Response Payloads on Migrated Fressnapf Hardware:** ✅ **RESOLVED** — All 9 read-only endpoints tested and verified on a migrated Gen `2.1` dog tracker (see Section 5.1).
5. **Exact Units & Ordering:** ✅ **RESOLVED** — Verified from real payloads (see Section 5.1).
6. **Rate Limits & Caching:** ⚠️ **IMPORTANT FINDING** — IP-level rate limiting is active! ~9 rapid requests to `/magic_link_authentications` triggered `HTTP/2 429` (`{"status":429,"error":"Too Many Requests"}`) with **no `Retry-After` header**. Client must minimize requests per poll and back off gracefully on `429`.
7. **Real-Time / Push Availability:** ✅ **CONFIRMED POLLING ONLY** — No WebSocket, SSE, or webhook endpoints exist (`cloud_polling`).
8. **HTTP `402` Handling (Expired Subscription):** ✅ **DESIGNED** — Spec confirms `402` on device endpoints when service ends; client will expose a dedicated exception so HA logs a clear repair/warning without forcing unnecessary re-auth.

---

## 4. Confirmed Requirements & Architecture Decisions

All initial planning decisions are now confirmed:

- **Target Home Assistant Version:** Home Assistant **2026.12+**
- **Repository & Licensing:**
  - GitHub Repository: `https://github.com/seuffert/ha-itsmydog` (public)
  - License: **MIT** (`LICENSE`)
  - AI Contributor Guidelines: **`AGENTS.md`** at the repository root
- **Strict No-PII / Privacy Policy (Mandatory Across Entire Repo):**
  - **No code, test fixtures, config examples, or Markdown files may EVER contain personal information** (no real email addresses, phone numbers, real names, addresses, user IDs, tracker serial numbers, access/polling tokens, signed ActiveStorage URLs, or real GPS coordinates).
  - Always use clearly synthetic placeholder values (e.g., `user@example.com`, `000000000`, `Buddy`, `50.000000`/`8.000000`, `test-token-placeholder`).
- **Distribution Target:** Home Assistant **Marketplace** custom integration (`https://contributors.home-assistant.io/marketplace/guides/integrations/`)
  - Root `hacs.json` with `"homeassistant": "2026.12.0"` (required by the HA Marketplace).
  - Integration code under `custom_components/itsmydog/` with `manifest.json` including `"categories": ["pets"]` and `"connectivity": ["cloud"]` for Marketplace catalog discovery.
  - **Modular API Client:** Keep the async IoT Venture Pet Tracker API v3 client strictly decoupled from Home Assistant (e.g., `custom_components/itsmydog/api/` with zero `homeassistant.*` imports, typed models, and clean exception hierarchy) so it installs seamlessly via Marketplace today and can be extracted to a standalone PyPI package later if desired.
- **Account / Hardware Baseline:** 1 migrated Fressnapf GPS Tracker on IT'S MY DOG with an active plan/trial.
- **Polling Strategy:**
  - **Default fixed conservative interval** (e.g., 15 minutes, matching `fressnapf_tracker` to stay polite to the cloud API and preserve tracker/server friendliness).
  - **User-configurable** interval via Options Flow (e.g., down to shorter intervals when needed for faster zone detection).
  - **Manual refresh** support (both `homeassistant.update_entity` and an optional Refresh `button` entity, plus automatic refresh after control actions like toggling live tracking/flashlight/energy saving).
- **In-Scope Features (v1):**
  1. **Location & Device Health:** `device_tracker` (GPS lat/lng + `gps_accuracy` from `h_pos_error`), `battery`, `charging`, `offline`, `last_seen_at`, `subscription_end` (`continuous_servicebookings_until`), `led_activatable`.
  2. **Device Controls:** `live_tracking` (`switch`, plus optional duration `select` / `ends_at` sensor), `energy_saving` (`switch` + `ends_at`), `flashlight` (`switch`), `transmission_mode` (`sensor`).
  3. **Activity & Wellbeing:** Today's `movement_minutes` (`sensor`), daily `movement_goal` (`number`, 15–180 min in steps of 5), `goal_reached` (`binary_sensor`), `intensity_ratio` (`sensor`), `suggested_minutes` (`sensor`).
  4. **Walks / Trips:** Latest walk summary sensors (`distance`, `duration`, `average_speed`, `started_at`, `ended_at`) + potential service/attributes for recent trip history.
  5. **Safety Zones / Fences:** Expose IMD fences and notification mute toggles, and support zone entry/exit automation triggers.
- **Out of Scope for v1 (Deferred / Future Ideas):**
  - Pet profile & weight entry management (`pet_profile`, `weight_entries`).
  - **HA Android Companion App notification bridge (future / outside v1 scope):** Since `Pet Tracker API V3` only sends real-time geofence push alerts to registered mobile FCM/APNs tokens (`PATCH /token`) and offers no webhooks/callbacks/WebSockets, an optional future documentation/blueprint pattern can bridge Android Companion App's `Last Notification` sensor (allowlisting `com.iotventure.itsmydog`) to trigger instant HA automations + an on-demand `Refresh Now` button press. **For v1, we focus exclusively on pure API polling.**

### 4.1 Key Design Note: Zone Entry / Exit Automation Goal (Pure API Polling in v1)

One primary automation goal is **triggering HA automations when the dog leaves or enters a security/home zone**. For v1, this relies strictly on **pure API polling**:
- **HA Native Zones + `device_tracker`:** When `device_tracker.itsmydog_<name>` reports `lat`/`lng`/`gps_accuracy`, Home Assistant automatically computes which HA `zone.*` (including `zone.home`) the dog is in, enabling standard HA `zone` / `state` triggers natively.
- **IMD Safety Zones (`/fences`):** The API exposes fence definitions (`name`, `lat`, `lng`, `radius`, `direction`, `notification_setting`), which we evaluate client-side (a `binary_sensor` per fence showing whether the latest GPS position is inside each IMD Safe Zone, plus `switch` entities for `notification_setting.notifications`).
- **Latency Trade-Off:** Because `Pet Tracker API V3` has **no push/webhook/WebSocket endpoint** (only mobile FCM/APNs `push_token`), Home Assistant learns about a zone crossing on the **next poll** (bounded by both the tracker's `movement_sending_interval` — e.g. 5 min in `base`, 15 s in `live_tracking` — and the HA polling interval).
  - Pure-API mitigation options built into v1:
    1. User-configurable polling interval in Options Flow (keeping a conservative default, e.g., 15 min, with automatic `429` exponential backoff).
    2. Event-driven manual refresh via HA automations (e.g., pressing the **Refresh Now** button or calling `homeassistant.update_entity` when a door sensor opens).

### 4.2 Remaining Pre-Implementation Checklist

- [x] Complete Phase 1 live read-only API tests (auth, multi-session behavior, real payloads, units, and rate limits verified).
- [x] Confirm IT'S MY DOG account authenticates via **email Magic Link** (`Pet Tracker API V3`, `app_brand: "its_my_dog"`).
- [x] Initialize git repository (`https://github.com/seuffert/ha-itsmydog`), MIT `LICENSE`, `AGENTS.md`, Python dev/test setup (`ruff`, `pytest`), and `hacs.json`.

---

## 5. Phase 1: Live API Test Runbook (User-Executed `curl`)

> **Privacy Note:** Never commit tokens, email addresses, serial numbers, or real home GPS coordinates into git or `PLAN.md`. Redact personal values before sharing outputs.

### Step 1: Request Magic Link (`Pet Tracker API V3`)

Replace `<YOUR_IMD_EMAIL>` with your IT'S MY DOG account email:

```bash
curl -i -s -X POST "https://platform.iot-venture.com/api/pet_tracker/v3/magic_link_authentications" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json" \
  -d '{"user": {"email": "<YOUR_IMD_EMAIL>", "app_brand": "its_my_dog", "langcode": "de"}}'
```

**What to observe:**
- Expected: `HTTP/2 200` with `{"user_token": {"token_valid": false, "polling_token": "..."}}` AND an email in your inbox with a Magic Link.
- If `HTTP/2 422` (`email: has already been taken`), note the exact response — that tells us an existing user needs a different flow or endpoint!
- Also check your **IT'S MY DOG mobile app** after Step 2 to see if it stays logged in!

### Step 2: Click Magic Link & Retrieve `access_token`

After clicking the link in your email, run (replacing `<POLLING_TOKEN>` with the `polling_token` from Step 1):

```bash
curl -i -s -X GET "https://platform.iot-venture.com/api/pet_tracker/v3/magic_link_authentications/check_user_token" \
  -H "Authorization: Token token=<POLLING_TOKEN>" \
  -H "Accept: application/json"
```

**What to observe:**
- Expected: `HTTP/2 200` with `{"user_token": {"token_valid": true, "access_token": "..."}}`.
- Note any interesting response headers (caching, rate limits, expiry).

### Step 3: Read-Only Endpoint Probes

Export your token in your shell (only lives in your current shell session):

```bash
export IMD_TOKEN="<ACCESS_TOKEN_FROM_STEP_2>"
```

1. **User profile & device list:**
```bash
curl -s -H "Authorization: Token token=$IMD_TOKEN" "https://platform.iot-venture.com/api/pet_tracker/v3/user" | jq .
curl -s -H "Authorization: Token token=$IMD_TOKEN" "https://platform.iot-venture.com/api/pet_tracker/v3/devices" | jq .
```

2. **Device details, status, positions, fences, activity, movement goal, trips** (replace `<SERIAL>` with your tracker's `serialnumber` from `/devices`):
```bash
export SN="<SERIAL>"
export TODAY=$(date +%Y-%m-%d)
export WEEK_AGO=$(date -d "7 days ago" +%Y-%m-%d)

for ep in \
  "devices/$SN" \
  "devices/$SN/status" \
  "devices/$SN/positions" \
  "devices/$SN/fences" \
  "devices/$SN/movement_goal?time_zone=Europe/Berlin" \
  "devices/$SN/activity_days?from=$WEEK_AGO&to=$TODAY&time_zone=Europe/Berlin" \
  "devices/$SN/trips"; do
  echo "=== GET /$ep ==="
  curl -s -w "\n[HTTP %{http_code}]\n" \
    -H "Authorization: Token token=$IMD_TOKEN" \
    "https://platform.iot-venture.com/api/pet_tracker/v3/$ep" | jq .
done
```

*(Optionally, if `/trips` returns a trip ID, also test `GET /devices/$SN/trips/<TRIP_ID>` to see `datapoints` format and confirm `distance` / `average_speed` units.)*

### 5.1 Verified Live API Findings (Sanitized)

Captured on 2026-12-24 against a migrated Fressnapf Gen `2.1` dog tracker (`type: "dog"`, `open_ended: false`):

1. **HTTP 429 Rate Limiting:**
   - Triggered on IP after ~9 rapid POST requests to `/magic_link_authentications`.
   - Response: `HTTP/2 429`, body `{"status":429,"error":"Too Many Requests"}`, **no `Retry-After` header**.
   - **Action:** Client must catch `429` (`RateLimitError`), apply exponential backoff, and minimize requests per poll cycle.
2. **Undocumented Extra Fields in `GET /user`:**
   - Returns additional fields not in the OpenAPI schema: `address`, `langcode`, `system_of_measurement` (`"metric"`), `notification_enabled`, `notification_critical_alerts_enabled`, `notification_geofence_enabled`, `power_change_notification`.
   - **Action:** All API models MUST ignore unknown extra JSON fields (defensive parsing).
3. **Critical Quirk — `features.geofence` is `false` Even When Fences Work!**
   - `GET /devices/{sn}` returned:
     ```json
     "features": {
       "flash_light": true,
       "energy_saving_mode": true,
       "geofence": false,
       "flexible_live_tracking": true,
       "pet_activity": true
     }
     ```
   - Yet `GET /devices/{sn}/fences` succeeded with an active fence (`name`, `lat`, `lng`, `radius: "110.0"`, `direction: "outgoing"`, `notification_setting: {"notifications": true, "critical": true}`)!
   - **Action:** **Never** gate `/fences` on `features.geofence`; always fetch `/fences` directly and handle empty/404 gracefully.
4. **Hardware Capabilities & Intervals (Migrated Gen 2.1):**
   - `movement_sending_interval`: `base: 300` s (5 min), `live_tracking: 15` s, `energy_saving: 600` s (10 min).
   - `live_tracking_durations`: `[60, 120, 240, null]` (60 min, 120 min, 240 min, or `null` = indefinite until disabled).
   - `status.led_activatable`: `false` when resting/idle (even though `features.flash_light: true`).
5. **Verified Data Formats, Units & Array Ordering:**
   - **`/positions`**: Ordered **newest first** (`positions[0]` is latest). Without `?from=`, returns full 24h history (~170+ fixes, large JSON). Always pass `?from=<last_received_at>` on subsequent polls! `lat`/`lng` are decimal **strings**; `h_pos_error` is integer **meters** (observed `1`–`8`).
   - **`/fences`**: `lat`, `lng`, `radius` are decimal **strings** (`radius` in **meters**, e.g. `"110.0"`).
   - **`/trips`**: Ordered **newest first** (`trips[0]` is latest). Verified math across 10 real trips:
     - `distance`: **meters** (`int`)
     - `duration_s`: **seconds** (`int`)
     - `average_speed`: **km/h** (`int`, floor/truncated from `distance / duration_s * 3.6`)
   - **`/activity_days`**: Ordered **oldest first** (`activity_days[-1]` / matching today's ISO date is today). Days without data have `movement_minutes: null`, `intensity_ratio: null`, `goal_reached: false`. Passing `from=<today>&to=<today>&time_zone=<ha_tz>` keeps daily polling tiny!
   - **`icon` URL**: Rails ActiveStorage signed redirect URL with an **expiration timestamp** (`exp` ~7 days ahead). Must be refreshed from `/devices/{sn}` periodically rather than cached permanently.

---

## 6. Phase 2: Proposed Architecture & Entity Specification

### 6.1 Repository & Module Layout (HA 2026.12+ Marketplace)

```text
ha-itsmydog/
├── .github/workflows/
│   ├── ci.yaml                        # ruff lint/format, mypy, pytest (pytest-homeassistant)
│   ├── hassfest.yaml                  # home-assistant/actions/hassfest
│   └── validate.yaml                  # hacs/action (Marketplace validation, category: integration)
├── .gitignore
├── AGENTS.md                          # AI & developer guidelines (no-PII, HA 2026.12+, api/ boundary, 429 backoff)
├── LICENSE                            # MIT License
├── hacs.json                          # Required by HA Marketplace ("homeassistant": "2026.12.0")
├── pyproject.toml                     # Python 3.14+, ruff (HA Core rules), mypy strict, pytest-homeassistant
├── README.md                          # Marketplace-ready README with ha-marketplace exclude markers
├── PLAN.md
├── custom_components/
│   └── itsmydog/
│       ├── manifest.json              # domain, version, issue_tracker, categories: ["pets"], connectivity: ["cloud"]
│       ├── brand/                     # Custom integration icon.png / logo.png (no HA-branded imagery)
│       ├── translations/
│       │   ├── en.json                # Complete English translations (custom integrations do NOT use strings.json)
│       │   └── de.json                # German translations
│       ├── __init__.py                # Entry setup, coordinators, unload
│       ├── const.py                   # Domain, defaults, config keys
│       ├── config_flow.py             # Magic Link flow (probatio + async_show_progress) + Options Flow + Reauth
│       ├── coordinator.py             # Two-tier polling coordinators + automatic 429 exponential backoff
│       ├── entity.py                  # Shared ItsMyDogEntity base class & DeviceInfo
│       ├── device_tracker.py          # GPS tracker (lat, lng, gps_accuracy, entity_picture)
│       ├── sensor.py                  # Battery, last_seen, transmission_mode, activity, trips, subscription, etc.
│       ├── binary_sensor.py           # Charging, offline, led_activatable, goal_reached, per-fence inside/outside
│       ├── switch.py                  # Live tracking, energy saving, flashlight, per-fence notifications/critical
│       ├── number.py                  # Daily movement goal (15–180 min, step 5)
│       ├── select.py                  # Live tracking duration preset (60 / 120 / 240 / Indefinite)
│       ├── button.py                  # Manual refresh button
│       └── api/                       # Zero HA imports — cleanly extractable standalone async client!
│           ├── __init__.py
│           ├── client.py              # Async aiohttp client, Token auth, 401/402/429 handling
│           ├── models.py              # Typed dataclasses (ignore unknown fields)
│           └── exceptions.py          # AuthError, PaymentRequiredError, RateLimitError, ConnectionError
└── tests/                             # Unit & HA integration tests (pytest-homeassistant + synthetic fixtures)
```

### 6.2 Rate-Limit-Friendly Two-Tier Polling & Automatic `429` Backoff Design

To respect IoT Venture's IP rate limits while supporting configurable intervals and zone triggers:

1. **Fast Coordinator (`ItsMyDogStatusCoordinator`)** — default **15 minutes** (user-configurable in Options Flow, e.g., 1–60 min; plus manual refresh):
   - `GET /devices/{sn}/status` (1 call)
   - `GET /devices/{sn}/positions?from=<last_received_at>` (1 call — tiny incremental response; falls back to unfiltered on first boot or if empty)
   - **Total: only 2 lightweight requests per device per poll!**
2. **Slow Coordinator (`ItsMyDogDetailsCoordinator`)** — default **60 minutes** (also refreshed on manual refresh button or after related writes like changing `movement_goal` / fence toggles):
   - `GET /devices/{sn}` (subscription end, features, fresh signed `icon` URL)
   - `GET /devices/{sn}/fences` (Safe Zones & notification settings)
   - `GET /devices/{sn}/movement_goal?time_zone=<ha_tz>`
   - `GET /devices/{sn}/activity_days?from=<today>&to=<today>&time_zone=<ha_tz>`
   - `GET /devices/{sn}/trips?from=<7_days_ago>`
   - **Total: 5 requests per hour** (keeps daily request count very low while keeping activity, trips, fences, and signed icon URL fresh).
3. **Optional Activity Sync:** Alternatively, `activity_days` for today can be included in the fast poll if the user wants movement minutes updated every 15 min (3 calls/poll) — or stay on a 15–30 min cadence.
4. **Automatic Exponential Backoff on `HTTP 429 Too Many Requests`:**
   - **API Client (`api/client.py`):** Detects `HTTP 429`, parses `Retry-After` if ever provided, and raises `RateLimitError(retry_after=...)` without issuing immediate tight retries. Also enforces a shared per-client cooldown timestamp (`rate_limited_until`) so concurrent coordinators/entities do not pile additional requests onto a throttled IP.
   - **Coordinator (`coordinator.py`):** On `RateLimitError`, dynamically increases `update_interval` with **exponential backoff** (`base * 2^attempt`, e.g., `15m → 30m → 60m → 120m` capped at 2 hours, or `retry_after` if larger), logs a single clear warning, and keeps entities gracefully in backoff without hammering the server. On the first successful `200` response, resets the backoff counter and restores the user's configured `update_interval` automatically.
   - **Config Flow (`config_flow.py`):** Polls `check_user_token` conservatively (e.g., every 5–10 s) and surfaces a dedicated translated `"rate_limited"` error immediately if `429` occurs.

### 6.3 Proposed Home Assistant Entities (Per Tracker)

| Platform | Entity | Source Field / Endpoint | Notes / Automation Value |
|---|---|---|---|
| `device_tracker` | **Location** | `positions[0]` (`lat`, `lng`, `h_pos_error`) | Integrates with HA **Zones** (`zone.home`, custom zones) for native enter/leave triggers & map history; exposes fresh `icon` as `entity_picture`. |
| `sensor` | **Battery** | `status.battery` | `%`, `SensorDeviceClass.BATTERY`, diagnostic |
| `sensor` | **Last Seen** | `status.last_seen_at` | `SensorDeviceClass.TIMESTAMP`, diagnostic |
| `sensor` | **Transmission Mode** | `status.transmission_mode` | `ENUM`: `base`, `energy_saving`, `live_tracking`, `no_service`, `special` |
| `sensor` | **Live Tracking Ends At** | `status.live_tracking.ends_at` | `TIMESTAMP` (nullable when off or indefinite) |
| `sensor` | **Energy Saving Ends At** | `status.energy_saving.ends_at` | `TIMESTAMP` (nullable) |
| `sensor` | **Subscription End** | `device.continuous_servicebookings_until` | `TIMESTAMP`, diagnostic |
| `sensor` | **Movement Today** | `activity_days[today].movement_minutes` | `min`, `TOTAL_INCREASING` (long-term HA statistics!) |
| `sensor` | **Activity Intensity** | `activity_days[today].intensity_ratio` | Ratio (e.g. `1.0` = normal, attributes: `normal_min`, `normal_max`, `baseline_days`) |
| `sensor` | **Suggested Movement Goal** | `movement_goal.suggested_minutes` | `min`, diagnostic |
| `sensor` | **Last Walk Distance** | `trips[0].distance` | `m`, `SensorDeviceClass.DISTANCE` (attributes: `started_at`, `ended_at`, `trip_id`) |
| `sensor` | **Last Walk Duration** | `trips[0].duration_s` | `s`, `SensorDeviceClass.DURATION` |
| `sensor` | **Last Walk Avg Speed** | `trips[0].average_speed` | `km/h`, `SensorDeviceClass.SPEED` |
| `binary_sensor` | **Charging** | `status.charging` | `BinarySensorDeviceClass.BATTERY_CHARGING`, diagnostic |
| `binary_sensor` | **Online / Connected** | `not status.offline` | `BinarySensorDeviceClass.CONNECTIVITY`, diagnostic |
| `binary_sensor` | **Flashlight Available** | `status.led_activatable` | Diagnostic (explains when flashlight can be activated) |
| `binary_sensor` | **Daily Movement Goal Reached** | `activity_days[today].goal_reached` | Great trigger for evening reminders if dog hasn't met goal! |
| `binary_sensor` | **Safe Zone: `<Fence Name>`** *(per fence)* | Computed via haversine distance from latest `position` to `fence.{lat,lng,radius}` | **`PRESENCE` / `SAFETY` — `on` when inside IMD Safe Zone, `off` when outside!** Direct trigger for *"dog leaves or enters Home/security zone"* matching the exact IMD fence radius! |
| `switch` | **Live Tracking** | `POST/DELETE .../live_tracking` | Uses selected duration preset (or indefinite) |
| `switch` | **Energy Saving** | `POST/DELETE .../energy_saving` | Toggles tracker energy saving mode |
| `switch` | **Flashlight** | `POST/DELETE .../flashlight` | Enabled if `features.flash_light`; handles `led_activatable == false` cleanly |
| `switch` | **Safe Zone Alerts: `<Fence Name>`** *(per fence)* | `PATCH .../fences/{id}/notification_setting` | Mute/unmute IMD app push alerts for each fence from HA |
| `select` | **Live Tracking Duration** | `device.live_tracking_durations` | Options dynamically built from API (e.g. `60 min`, `120 min`, `240 min`, `Until turned off`) |
| `number` | **Daily Movement Goal** | `GET/PUT .../movement_goal` | Editable slider/box (`min: 15`, `max: 180`, `step: 5`, `min`) |
| `button` | **Refresh Now** | Triggers both coordinators | Immediate manual refresh (also callable from automations!) |

---

## 7. Project Roadmap & Progress

### Phase 0: Information Gathering & API Discovery
- [x] Research IT'S MY DOG migration info (`itsmydog.com`)
- [x] Inspect IoT Venture Swagger docs (`platform.iot-venture.com/docs`)
- [x] Discover & download `api_pet_tracker_v3.yaml` (and compare with `api_phone_v2.yaml` & `api_web_v1.yaml`)
- [x] Inspect existing official HA `fressnapf_tracker` integration & auth flow
- [x] Verify `Pet Tracker API V3` endpoint reachability & `app_brand: "its_my_dog"`
- [x] Research HA 2026.11+ Marketplace custom integration requirements (`hacs.json`, `manifest.json`)
- [x] Create & update `PLAN.md` with user requirements & decisions

### Phase 1: Live API Verification (with User Assistance)
- [x] Test Magic Link authentication flow (`POST /magic_link_authentications` → email click → `GET /check_user_token`)
- [x] Test all read-only endpoints: `/user`, `/devices`, `/devices/{sn}`, `/status`, `/positions`, `/activity_days`, `/movement_goal`, `/fences`, `/trips`
- [x] Document sanitized real response structures, units, quirks, and rate limits in `PLAN.md`
- [x] Confirm mobile app stays logged in (multi-session verified!)
- [x] Test `live_tracking` and `flashlight` controls on a real tracker (on and off)
- [ ] Test the remaining write/control endpoints (`energy_saving`, `movement_goal`, `fences/.../notification_setting`)

### Phase 2: Architecture & Design
- [x] Draft modular API client layout, two-tier rate-limit-friendly polling + `429` exponential backoff design, and full entity map in `PLAN.md`
- [x] Incorporate repo metadata (`github.com/seuffert/ha-itsmydog`, MIT `LICENSE`, `AGENTS.md`) and strict no-PII policy
- [x] Create repository scaffolding (`AGENTS.md`, `LICENSE`, `.gitignore`, `hacs.json`, `pyproject.toml`, `README.md`, `.github/workflows/{ci,hassfest,validate}.yaml`)

### Phase 3: Implementation (Modular Client + HA Marketplace Integration)
- [x] Initialize git repository & configure remote (`https://github.com/seuffert/ha-itsmydog`)
- [x] Set up Docker-based Python 3.14 dev/build/test environment (`Dockerfile.dev`, `compose.yaml`, `.dockerignore` with `ruff`, `mypy`, `pytest-homeassistant`)
- [x] Implement standalone async API client (`custom_components/itsmydog/api/`) with automatic `429` cooldown/backoff support and offline unit tests using strictly synthetic fixtures (`tests/test_api_models.py`, `tests/test_api_client.py`)
- [x] Create `custom_components/itsmydog/manifest.json`, `translations/{en,de}.json`, and `brand/` assets (`icon.png`, `icon@2x.png`)
- [x] Implement HA Marketplace integration (`custom_components/itsmydog/`: `config_flow`, `coordinator`, `device_tracker`, `sensor`, `binary_sensor`, `switch`, `number`, `select`, `button`)

### Phase 4: Testing & Refinement
- [x] Offline unit & HA integration tests (`pytest-homeassistant`: 62 tests across API models/client, config/options/reauth flows, coordinators/429 backoff, diagnostics redaction, and all 7 platforms)
- [x] Initial live testing on Home Assistant 2026.12+ (Magic Link config flow, entity loading, GPS map, manual refresh verified; removed deprecated `battery_level` override on `TrackerEntity`)
- [x] GitHub CI & Marketplace validation passing (`CI`, `Validate with hassfest`, `Validate Marketplace` / `hacs/action` 10/10)
- [x] Publish `0.1.0-alpha.2` GitHub pre-release (`https://github.com/seuffert/ha-itsmydog/releases/tag/0.1.0-alpha.2`)
- [x] Add cumulative `Total walk distance` (`TOTAL_INCREASING` + `RestoreEntity`), diagnostic sensors (`Last status sync`, `Last details sync`, `GPS sending interval`), tracker/subscription metadata attributes, HA `diagnostics.py` (with PII redaction), and harden API timeout/`OSError` handling
- [x] Harden error recovery (`0.1.0-alpha.4`): per-tracker `402` handling, setup retry after `429`, backoff floor, position expiry, Safe Zone boundary accuracy, Magic Link outage tolerance, diagnostics after failed setup, fence rename/delete
- [x] Keep partial details data when a single endpoint fails
- [x] Detect added/removed trackers via **Refresh Now** or a reload only (deliberately not during regular polling)
- [x] Keep tracker serial numbers out of log messages
- [x] Keep Safe Zone state while a resting tracker is still reported as online (it can be silent for 6+ hours); **Maximum position age** only applies when it is offline or the API is unreachable
- [x] Default live tracking duration of 60 minutes
- [ ] Flashlight switch is unavailable whenever `led_activatable` is `false`, even if the light is on, so it cannot be turned off from Home Assistant. Check on real hardware whether both can occur together
- [x] Show the inactive service plan repair issue also when a plan expires while the integration is running
- [x] Poll status and position faster while live tracking is active (own option, default 2 minutes; never slower than the normal interval; `429` backs off from the normal interval)
- [x] Lock development dependencies (`uv.lock`) for CI and the dev container. The hassfest and HACS actions stay unpinned on purpose: both pull their latest validator image anyway
- [x] Run `Validate Marketplace` and `hassfest` only once per release (push trigger limited to `main`)
- [ ] Retake the Sensors screenshot once Safe Zones show a real state, and add a map screenshot with a made-up location
- [ ] Soak testing in Home Assistant (Marketplace install with pre-releases enabled, zone entry/exit automations, write/control actions, long-term activity/walk statistics, reauth)

### Phase 5: Beta (`0.1.0-beta.1`)

Switch when all of these are met (earliest about one week after `0.1.0-alpha.8`, released 2026-12-26):

- [x] Confirmed working on a migrated Fressnapf tracker and on a tracker bought directly from IT'S MY DOG (first impression from a second user)
- [x] Bug report form for GitHub issues
- [ ] All controls tested on a real tracker (open: energy saving, movement goal, fence alerts)
- [ ] Flashlight switch stays available while the light is on
- [ ] Safe Zones stay `on` through a long rest and change `on` → `off` when the dog leaves
- [ ] Live tracking on a real walk without rate limiting (`rate_limit_backoff_count` stays at 0)
- [ ] About one week without a serious bug; sign-in lasts and walk totals add up
- [ ] Final decision on entity names and options, because they stay stable from beta on

A serious bug means another alpha and a few more days of testing. During beta: mainly fixes, no big new features, still published as a pre-release. Stable follows after a few quiet weeks with several users.

### Phase 6: Stable Release & Marketplace Catalog (`0.1.0`)

Until listed, users install through the Marketplace link in `README.md` (needs a GitHub connection).

- [ ] Publish `0.1.0` as a regular GitHub release (not a pre-release) after a few quiet weeks of beta, with all validation workflows passing
- [ ] Update the alpha notice, stage badge, and pre-release install step in `README.md`
- [ ] Submit to the Marketplace catalog: add `seuffert/ha-itsmydog` in alphabetical order to the `integration` file of [hacs/default](https://github.com/hacs/default), on a new branch of a fork under the maintainer's own account
- [ ] Fill in the pull request template completely, with links to the release and to passing `hacs/action` and `hassfest` runs. Do not request reviewers: such pull requests are closed

All other [catalog requirements](https://contributors.home-assistant.io/marketplace/guides/catalog/) were met on 2026-12-26. The official guide says reviews take months.
