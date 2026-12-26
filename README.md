# IT'S MY DOG for Home Assistant

<!-- ha-marketplace:exclude-start -->
[![GitHub Release](https://img.shields.io/github/v/release/seuffert/ha-itsmydog?include_prereleases&style=flat-square)](https://github.com/seuffert/ha-itsmydog/releases)
[![Project Stage: Alpha](https://img.shields.io/badge/stage-alpha-orange?style=flat-square)](https://github.com/seuffert/ha-itsmydog/releases)
[![Home Assistant 2026.12+](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-41BDF5?style=flat-square&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![CI](https://github.com/seuffert/ha-itsmydog/actions/workflows/ci.yaml/badge.svg)](https://github.com/seuffert/ha-itsmydog/actions/workflows/ci.yaml)
[![Validate with hassfest](https://github.com/seuffert/ha-itsmydog/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/seuffert/ha-itsmydog/actions/workflows/hassfest.yaml)
[![Validate Marketplace](https://github.com/seuffert/ha-itsmydog/actions/workflows/validate.yaml/badge.svg)](https://github.com/seuffert/ha-itsmydog/actions/workflows/validate.yaml)
[![License: MIT](https://img.shields.io/github/license/seuffert/ha-itsmydog?style=flat-square)](LICENSE)
<!-- ha-marketplace:exclude-end -->

Home Assistant custom integration for **IT'S MY DOG** GPS pet trackers (operated by IoT Venture GmbH, including migrated Fressnapf GPS Trackers) using the IoT Venture Pet Tracker API v3.

> **Alpha Release (`0.1.0-alpha.7`) — Early Development:** This integration is in early development and active testing. Entity names, unique IDs, configuration options, and behavior may change before `1.0.0`, and unexpected bugs may occur. Please back up your Home Assistant configuration before testing and report any issues you encounter.

## Features

- **GPS Location & Zone Tracking (`device_tracker`):** Current coordinates, GPS accuracy, pet icon, and native Home Assistant Zone integration for enter/leave automations.
- **Safe Zones / Fences (`binary_sensor`, `switch`):** Presence indicators (`on` inside / `off` outside) for each configured IT'S MY DOG Safe Zone and per-fence alert mute toggles.
- **Tracker Health & Diagnostics (`sensor`, `binary_sensor`, `diagnostics`):** Battery level, charging status, connected status, last seen timestamp, flashlight availability, subscription end date, active GPS sending interval, last status/details sync timestamps, and redacted Home Assistant Diagnostics download.
- **Device Controls (`switch`, `select`, `button`):** Live tracking toggle with selectable session durations, energy-saving mode, flashlight toggle, transmission mode sensor, and manual refresh button.
- **Activity & Walks (`sensor`, `binary_sensor`, `number`):** Daily movement minutes, editable daily movement goal (15–180 min), goal-reached indicator, activity intensity ratio, suggested goal, latest walk distance/duration/average speed, and cumulative **Total walk distance** (`TOTAL_INCREASING`, persisted across restarts for HA Long-Term Statistics & Utility Meter monthly/yearly totals).
- **Rate-Limit Friendly Polling:** Two-tier cloud polling (configurable fast status/position and slow details intervals in Options), faster status/position polling during live tracking (default 2 minutes), with automatic exponential backoff on HTTP 429 responses.

## Screenshots

The tracker's device page in Home Assistant:

| Sensors | Diagnostics |
| :---: | :---: |
| <img src="https://raw.githubusercontent.com/seuffert/ha-itsmydog/main/screenshots/Sensors.png" alt="Sensors: activity, walks, safe zone, and transmission mode" width="400"> | <img src="https://raw.githubusercontent.com/seuffert/ha-itsmydog/main/screenshots/Diagnostics.png" alt="Diagnostics: battery, connection, sync times, location, and refresh button" width="400"> |

| Controls | Configuration |
| :---: | :---: |
| <img src="https://raw.githubusercontent.com/seuffert/ha-itsmydog/main/screenshots/Controls.png" alt="Controls: energy saving, flashlight, and live tracking" width="400"> | <img src="https://raw.githubusercontent.com/seuffert/ha-itsmydog/main/screenshots/Configuration.png" alt="Configuration: movement goal, live tracking duration, and safe zone alerts" width="400"> |

<img src="https://raw.githubusercontent.com/seuffert/ha-itsmydog/main/screenshots/Device%20Info.png" alt="Device info: tracker model, hardware version, and masked serial number" width="400">

<!-- ha-marketplace:exclude-start -->
## Installation

Requires **Home Assistant 2026.12** or newer.

### Home Assistant Marketplace

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=seuffert&repository=ha-itsmydog&category=integration)

1. Click the button above (or open **Settings** → **Marketplace** and add `https://github.com/seuffert/ha-itsmydog` as a custom repository).
2. During alpha testing, enable **Include pre-releases** (or choose an alpha version under **Install another version**).
3. Install **IT'S MY DOG** and restart Home Assistant if prompted.

### Manual Installation (Development)

1. Copy `custom_components/itsmydog/` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=itsmydog)

1. Click the button above, or go to **Settings** → **Devices & services** → **Add integration** and search for **IT'S MY DOG**.
2. Enter the email address registered with your IT'S MY DOG account (or choose the advanced API access token option).
3. Click the Magic Link sent to your email — Home Assistant completes setup automatically while your mobile app remains logged in.
4. Optionally adjust the normal, live tracking, and details polling intervals and the maximum position age under the integration's **Configure** options.

## Safe Zone Behavior

- A Safe Zone keeps its state while the service reports the tracker as connected, even if a resting tracker sends nothing for hours.
- Once the tracker is offline for longer than the **maximum position age** (default 60 minutes, and never less than two status polling intervals), the Safe Zone becomes `unknown`. If Home Assistant cannot reach the service for that long, it becomes `unavailable`.
- A GPS fix too inaccurate to tell which side of the boundary the dog is on does not change the state.
- For leave/enter automations, trigger on `on` → `off` or `off` → `on` explicitly, so that `unknown` and `unavailable` do not trigger them.

## Polling & Privacy Notes

- The IoT Venture Pet Tracker API v3 does not expose webhooks or WebSockets; this integration uses pure cloud polling (`cloud_polling`).
- You can trigger on-demand updates at any time via the **Refresh Now** button entity or `homeassistant.update_entity`.
- If live tracking is started in the mobile app, Home Assistant only switches to the faster live tracking interval at its next normal poll. Press **Refresh Now** to switch immediately.
- After adding or removing a tracker in the app, press **Refresh Now** or reload the integration. Regular polling does not check for this.

## Development

See [AGENTS.md](AGENTS.md) and [PLAN.md](PLAN.md) for architecture details, coding standards, and test setup. All linting, type checking, and tests run reproducibly inside Docker:

```bash
docker compose build dev
docker compose run --rm dev ruff check .
docker compose run --rm dev ruff format --check .
docker compose run --rm dev mypy custom_components tests
docker compose run --rm dev pytest
```

## AI-Assisted Development Disclosure

This project is developed with the assistance of AI coding tools (used to help draft code, tests, and documentation). All architecture decisions, generated code, test results, and releases are reviewed, tested, and approved by a human maintainer.

## Disclaimer

This is an independent, unofficial community project developed purely in the maintainer's free time. It is **not** affiliated with, authorized, maintained, sponsored, or endorsed by **IoT Venture GmbH**, **IT'S MY DOG**, or **Fressnapf** in any way. All product names, trademarks, and registered trademarks are the property of their respective owners.

This integration is provided "as is", without warranty of any kind, and may break or stop working at any time if the upstream service or API changes. Use at your own risk.

## License

This project is licensed under the [MIT License](LICENSE).
