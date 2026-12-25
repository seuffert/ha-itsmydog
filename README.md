# IT'S MY DOG for Home Assistant

Home Assistant custom integration for **IT'S MY DOG** GPS pet trackers (operated by IoT Venture GmbH, including migrated Fressnapf GPS Trackers) using the IoT Venture Pet Tracker API v3.

> **Alpha Release (`0.1.0-alpha.1`) — Early Development:** This integration is in early development and active testing. Entity names, unique IDs, configuration options, and behavior may change before `1.0.0`, and unexpected bugs may occur. Please back up your Home Assistant configuration before testing and report any issues you encounter.

## Features

- **GPS Location & Zone Tracking (`device_tracker`):** Current coordinates, GPS accuracy, pet icon, and native Home Assistant Zone integration for enter/leave automations.
- **Safe Zones / Fences (`binary_sensor`, `switch`):** Presence indicators (`on` inside / `off` outside) for each configured IT'S MY DOG Safe Zone and per-fence alert mute toggles.
- **Tracker Health (`sensor`, `binary_sensor`):** Battery level, charging status, connected status, last seen timestamp, flashlight availability, and subscription end date.
- **Device Controls (`switch`, `select`, `button`):** Live tracking toggle with selectable session durations, energy-saving mode, flashlight toggle, transmission mode sensor, and manual refresh button.
- **Activity & Walks (`sensor`, `binary_sensor`, `number`):** Daily movement minutes, editable daily movement goal (15–180 min), goal-reached indicator, activity intensity ratio, suggested goal, and latest walk distance, duration, and average speed.
- **Rate-Limit Friendly Polling:** Two-tier cloud polling (configurable fast status/position and slow details intervals in Options) with automatic exponential backoff on HTTP 429 responses.

<!-- ha-marketplace:exclude-start -->
## Installation

Requires **Home Assistant 2026.12** or newer.

### Home Assistant Marketplace

1. Open **Settings** → **Marketplace** in Home Assistant.
2. Add this repository URL: `https://github.com/seuffert/ha-itsmydog`.
3. Install **IT'S MY DOG** and restart Home Assistant if prompted.

### Manual Installation (Development)

1. Copy `custom_components/itsmydog/` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

1. Go to **Settings** → **Devices & services** → **Add integration** and search for **IT'S MY DOG**.
2. Enter the email address registered with your IT'S MY DOG account.
3. Click the Magic Link sent to your email — Home Assistant completes setup automatically while your mobile app remains logged in.
4. Optionally adjust the polling interval under the integration's **Configure** options.

## Polling & Privacy Notes

- The IoT Venture Pet Tracker API v3 does not expose webhooks or WebSockets; this integration uses pure cloud polling (`cloud_polling`).
- You can trigger on-demand updates at any time via the **Refresh Now** button entity or `homeassistant.update_entity`.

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

## License

This project is licensed under the [MIT License](LICENSE).

This is an independent community integration and is not affiliated with or endorsed by IoT Venture GmbH or Fressnapf.
