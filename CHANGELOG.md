# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0-beta.1] - 2026-12-29

First beta release. Entity names, unique IDs, and configuration options are now considered stable.

### Fixed
- The **Flashlight** switch now stays available while the light is on even if `led_activatable` is `false`, so it can still be turned off from Home Assistant.

## [0.1.0-alpha.8] - 2026-12-26

### Fixed
- The repair issue for an inactive service plan now also appears when a plan expires while Home Assistant is running, not only during setup.

## [0.1.0-alpha.7] - 2026-12-26

### Added
- **Live tracking polling interval** option (default 2 minutes): status and position are fetched more often while live tracking is active.

## [0.1.0-alpha.6] - 2026-12-26

### Changed
- Live tracking now defaults to 60 minutes instead of "until turned off", to protect the battery. Existing installations keep their current setting, including the old default; change it with **Live tracking duration**.

### Fixed
- Safe Zones no longer become `unknown` while a resting tracker is still connected. **Maximum position age** now only applies once the tracker is offline or the service cannot be reached.

## [0.1.0-alpha.5] - 2026-12-26

### Added
- **Refresh now** also detects trackers added to or removed from the account. Regular polling does not check for this; reloading the integration does.
- `failed_parts` attribute on the **Last details sync** sensor, listing data that could not be updated.

### Changed
- Devices of trackers no longer in the account are removed when the integration loads.
- If only fences, movement goal, activity, or walks fail to update, that part keeps its previous data and everything else still updates.

### Fixed
- Tracker serial numbers no longer appear in log messages, or in diagnostics downloads via the repair issue for an inactive service plan.

## [0.1.0-alpha.4] - 2026-12-26

### Added
- **Maximum position age** option (default 60 minutes): Safe Zones become `unknown` once the tracker has been out of contact for longer.
- Repair issue for trackers without an active service plan. They are checked regularly and added automatically once the plan is active.
- `CHANGELOG.md` following the Keep a Changelog format.

### Changed
- The location and Safe Zones keep their last state through failed polls until the position is too old, so short outages no longer trigger zone automations.
- Safe Zones ignore GPS fixes too inaccurate to tell which side of the boundary the dog is on.
- Entities of Safe Zones deleted in the app are now removed from Home Assistant.

### Fixed
- One tracker without an active service plan (HTTP 402) no longer blocks setup of the whole account.
- Setup retries now wait for the rate-limit cooldown instead of sending more requests to a throttled IP.
- Rate-limit backoff no longer shortens polling intervals above 2 hours, and requests skipped during a cooldown no longer count as new failures.
- **Refresh now** and the sync sensors stay available when polling fails.
- Brief connection errors while waiting for the Magic Link no longer end the sign-in.
- Diagnostics can be downloaded when setup has failed.
- Safe Zone entity names follow renames made in the app.
- Transmission modes unknown to the integration show as `unknown` instead of raising an error.

## [0.1.0-alpha.3] - 2026-12-25

### Added
- Cumulative **Total walk distance** sensor (`SensorDeviceClass.DISTANCE`, `SensorStateClass.TOTAL_INCREASING`, persisted across restarts via `RestoreEntity`) deduplicating completed walks by trip ID for Home Assistant Long-Term Statistics and Utility Meter monthly/yearly totals.
- Diagnostic sensors for **Last status sync**, **Last details sync** (with active/base polling interval and rate-limit backoff attributes), and **GPS sending interval** (active hardware sending interval per transmission mode, with all mode intervals as attributes).
- Home Assistant **Download Diagnostics** support (`diagnostics.py`) at both config-entry and device level with strict PII redaction.
- Extra state attributes on `device_tracker` (`sampled_at`, `received_at`) and `subscription_end` (`open_ended`, `tracker_type`, `generation`, `migration_status`).
- English and German translations for all new sensors.
- GitHub status badges, Home Assistant Marketplace & setup My-links, and an unofficial project disclaimer in `README.md`.
- Offline tests covering cumulative walk distance accumulation/restore, diagnostics redaction, and API timeout/`OSError` handling.

### Changed
- Hardened external API calls in `ItsMyDogApiClient`: validate positive `request_timeout` and map bare `OSError` socket/DNS/unreachable-network failures to `ItsMyDogConnectionError`.
- Mapped `ItsMyDogConnectionError` explicitly to the translated `cannot_connect` error in `switch`, `number`, and `config_flow` token validation.

## [0.1.0-alpha.2] - 2026-12-25

### Added
- Initial Home Assistant 2026.12+ Marketplace custom integration (`custom_components/itsmydog/`) with MIT license, `hacs.json`, brand icons (`icon.png`, `icon@2x.png`), and English/German translations.
- Standalone async IoT Venture Pet Tracker API v3 client (`custom_components/itsmydog/api/`) with zero Home Assistant imports, typed defensive models, and shared `HTTP 429` cooldown.
- Config Flow supporting passwordless Magic Link sign-in (with progress indicator) and advanced API Access Token sign-in, plus Reauth, Reconfigure, and Options Flow (configurable fast & slow polling intervals).
- Two-tier polling coordinators (`ItsMyDogStatusCoordinator` and `ItsMyDogDetailsCoordinator`) with incremental `/positions?from=` queries and automatic exponential backoff on `HTTP 429`.
- Entity platforms: `device_tracker`, `sensor`, `binary_sensor` (including per-fence Safe Zone presence), `switch` (live tracking, energy saving, flashlight, per-fence alert toggles), `select` (live tracking duration), `number` (daily movement goal), and `button` (refresh now).
- Docker-first Python 3.14 development environment (`Dockerfile.dev`, `compose.yaml`) with `ruff`, strict `mypy`, `pytest-homeassistant`, and GitHub Actions workflows (`CI`, `hassfest`, `Validate Marketplace`).
- Alpha release notice and AI-assisted development disclosure in `README.md`.

### Removed
- Deprecated `battery_level` property override on `ItsMyDogTrackerEntity` (battery is provided by the dedicated `Battery` sensor entity).

[Unreleased]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-beta.1...HEAD
[0.1.0-beta.1]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.8...0.1.0-beta.1
[0.1.0-alpha.8]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.7...0.1.0-alpha.8
[0.1.0-alpha.7]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.6...0.1.0-alpha.7
[0.1.0-alpha.6]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.5...0.1.0-alpha.6
[0.1.0-alpha.5]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.4...0.1.0-alpha.5
[0.1.0-alpha.4]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.3...0.1.0-alpha.4
[0.1.0-alpha.3]: https://github.com/seuffert/ha-itsmydog/compare/0.1.0-alpha.2...0.1.0-alpha.3
[0.1.0-alpha.2]: https://github.com/seuffert/ha-itsmydog/releases/tag/0.1.0-alpha.2
