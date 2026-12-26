# AGENTS.md — Developer & AI Assistant Guidelines

This repository hosts **ha-itsmydog** (`custom_components/itsmydog`), a Home Assistant **Marketplace** custom integration for **IT'S MY DOG** GPS pet trackers (IoT Venture GmbH, Pet Tracker API v3).

Repository: `https://github.com/seuffert/ha-itsmydog`  
License: MIT (`LICENSE`)  
Target Runtime: **Home Assistant 2026.12+** (Python **3.14+**)

---

## 1. Non-Negotiable Rules

### 1.1 Strict No-PII / Privacy Policy
- **NEVER** commit or write any personal information into code, tests, fixtures, configs, logs, comments, or Markdown files.
- Prohibited data includes real email addresses, phone numbers, real names, home addresses, account/user IDs, tracker serial numbers, access or polling tokens, signed ActiveStorage icon URLs, and real GPS coordinates.
- Always use clearly synthetic placeholders in examples and test fixtures (e.g., `user@example.com`, `000000001`, `Buddy`, `50.000000` / `8.000000`, `test-access-token`).
- Never log `Authorization` headers, tokens, or raw email addresses (even at `DEBUG` level).

### 1.2 Original Implementation Only
- Do **not** copy code from the legacy `fressnapf_tracker` integration or `fressnapftracker` package.
- Build a clean, idiomatic integration following current Home Assistant Core & Marketplace best practices:
  - <https://contributors.home-assistant.io/marketplace/guides/integrations/>
  - <https://contributors.home-assistant.io/marketplace/reference/>
  - <https://contributors.home-assistant.io/core/integrations/>
  - <https://contributors.home-assistant.io/core/quality-scale/>

### 1.3 Scope Discipline (v1)
- v1 is strictly **pure API polling** (`iot_class: "cloud_polling"`). Do not add Android Companion App push bridges or unofficial FCM/APNs listeners.
- Keep `PLAN.md` updated as milestones are completed or design decisions evolve, and record user-facing changes under `[Unreleased]` in `CHANGELOG.md`.

### 1.4 No AI Trailers in Git Commits
- **NEVER** add `Co-authored-by` trailers (e.g., `Co-authored-by: Copilot ...`) or any other AI attribution footers to git commit messages.
- Create local commits only after explicit user confirmation, and **never** push without asking.

---

## 2. Architecture & Module Boundaries

### 2.1 Standalone API Client (`custom_components/itsmydog/api/`)
- **Zero Home Assistant imports** inside `custom_components/itsmydog/api/` so the client remains cleanly testable in isolation and extractable to a standalone PyPI package later.
- Accept an injected `aiohttp.ClientSession` (Home Assistant supplies this via `homeassistant.helpers.aiohttp_client.async_get_clientsession`). Because `aiohttp` ships with Home Assistant, do **not** add `aiohttp` to `manifest.json`'s `requirements`.
- Use typed `@dataclass(frozen=True, slots=True)` models with defensive parsing that **ignores unknown extra JSON fields** (the live API returns undocumented fields such as extra keys on `GET /user`).
- Raise a clean, typed exception hierarchy:
  - `ItsMyDogError` (base)
  - `ItsMyDogConnectionError` (timeouts, network/DNS/5xx errors)
  - `ItsMyDogAuthError` (`HTTP 401` — triggers HA reauth)
  - `ItsMyDogPaymentRequiredError` (`HTTP 402` — expired/missing service booking; must **not** trigger reauth)
  - `ItsMyDogRateLimitError` (`HTTP 429` — carries optional `retry_after: float | None`)

### 2.2 Verified IoT Venture Pet Tracker API v3 Quirks (Must Respect)
- Base URL: `https://platform.iot-venture.com`
- Auth: Passwordless Magic Link (`POST /api/pet_tracker/v3/magic_link_authentications` with `app_brand: "its_my_dog"` → `GET /api/pet_tracker/v3/magic_link_authentications/check_user_token` with `Authorization: Token token=<polling_token>` → `access_token`).
- **Rate Limiting (`HTTP 429`):** IP-level rate limiting is enforced and returns `{"status":429,"error":"Too Many Requests"}` **without** a `Retry-After` header.
  - The API client must track a shared cooldown window (`rate_limited_until`) so concurrent coordinators do not pile requests onto a throttled IP.
  - Coordinators must implement **automatic exponential backoff** on `ItsMyDogRateLimitError` (e.g., `2× → 4× → 8×` capped at 2 hours) and automatically reset back to the configured interval on the first successful response.
  - Config Flow polling for `check_user_token` must use a polite interval (5–10 s) and fail gracefully with a translated `"rate_limited"` error on `429`.
- **Fences quirk:** `device.features.geofence` may be `false` even when `/fences` is active and returns fences. **Never** gate `/fences` calls on `features.geofence`; always fetch `/fences` and handle empty responses gracefully.
- **Incremental positions:** `GET /devices/{sn}/positions` returns up to 24h of fixes (~170+ points) when called without `?from=`. Always pass `?from=<last_received_at>` on subsequent polls to keep payloads minimal.
- **Expiring icon URLs:** `device.icon` is a signed Rails ActiveStorage redirect URL that expires (~7 days). Refresh it periodically via the slow details coordinator rather than caching permanently.
- **Units & ordering:**
  - `positions`: newest first (`positions[0]` is latest); `lat`/`lng` are decimal strings; `h_pos_error` is integer meters.
  - `fences`: `lat`/`lng`/`radius` are decimal strings (`radius` in meters).
  - `trips`: newest first (`trips[0]` is latest); `distance` in meters, `duration_s` in seconds, `average_speed` in integer km/h.
  - `activity_days`: oldest first (`activity_days[-1]` / matching local ISO date is today); `movement_minutes` and `intensity_ratio` can be `null` on no-data days.

---

## 3. Home Assistant 2026.12+ & Marketplace Standards

### 3.1 Marketplace Packaging
- Root `hacs.json` is mandatory (`name`, `homeassistant: "2026.12.0"`).
- Integration lives exclusively in `custom_components/itsmydog/`.
- `manifest.json` must include: `domain`, `name`, `version` (matching git release tags), `documentation`, `issue_tracker`, `codeowners`, `config_flow: true`, `integration_type: "hub"`, `iot_class: "cloud_polling"`, `categories: ["pets"]`, `connectivity: ["cloud"]`.
- **Translations:** Custom integrations do **not** use `strings.json`. Place complete translation files directly in `custom_components/itsmydog/translations/en.json` (and `de.json`).
- **Brand assets:** Place icon/logo images in `custom_components/itsmydog/brand/` (never use Home Assistant branded imagery).
- **README markers:** Wrap GitHub-only installation sections in `<!-- ha-marketplace:exclude-start -->` / `<!-- ha-marketplace:exclude-end -->`.

### 3.2 Modern Home Assistant Python Patterns (2026.12+)
- **Python 3.14+ syntax:** Use native union syntax (`X | None`), `type` aliases (`type ItsMyDogConfigEntry = ConfigEntry[ItsMyDogRuntimeData]`), and `from typing import override` on overridden methods. Do **not** use `from __future__ import annotations`.
- **Schema validation:** Use **`probatio`** (not `voluptuous`, and never alias `probatio` as `vol`).
- **Timeouts & timezones:** Use stdlib `asyncio.timeout(...)` (not `async_timeout`) and `zoneinfo.ZoneInfo` / `homeassistant.util.dt` (not `pytz`).
- **Runtime data:** Store coordinators/client in `entry.runtime_data` via a typed dataclass (`ItsMyDogRuntimeData`), never in `hass.data[DOMAIN]`.
- **Entities:**
  - Inherit from a shared `ItsMyDogEntity(CoordinatorEntity[...])` base class with `_attr_has_entity_name = True`.
  - Use frozen `@dataclass(frozen=True, kw_only=True)` `EntityDescription` subclasses for platforms with multiple entities (`sensor`, `binary_sensor`, `switch`, etc.).
  - Set `translation_key` on every entity; keep all user-facing strings in `translations/en.json` (and `de.json`).
  - Stable `unique_id` values based on `device.serialnumber` (plus fence `id` for per-fence entities).
  - Proper `DeviceInfo` with `identifiers={(DOMAIN, device.serialnumber)}`, `manufacturer="IoT Venture"`, `model`, `sw_version`/`hw_version` as available, and `serial_number`.
  - Mark diagnostic entities (`EntityCategory.DIAGNOSTIC`) and configuration entities (`EntityCategory.CONFIG`) appropriately.
  - Set `PARALLEL_UPDATES` in platform modules where appropriate.
- **Config Flow & Options Flow:**
  - Magic Link setup using `async_show_progress` / `async_show_progress_done`.
  - Support `reauth` (triggered on `ConfigEntryAuthFailed`) and `OptionsFlow` (for configurable polling interval).
  - Never expose raw exception messages to the UI; map to translated error keys.
- **Logging:** Use lazy `%`-formatting (`_LOGGER.debug("...", val)`), never f-strings inside logger calls.

---

## 4. Code Style, Formatting & Quality Tooling (Docker-First)

**Always run builds, linting, type checking, and tests inside Docker** via `Dockerfile.dev` and `compose.yaml` (never install Python toolchains on the host) for full reproducibility and pinned Python 3.14 / Home Assistant 2026.12+ dependencies.

Build/rebuild the dev container (whenever `pyproject.toml`, `uv.lock`, or `Dockerfile.dev` changes):
- `docker compose build dev`

Exact dependency versions are locked in `uv.lock`, which CI and the dev container both use:
- Refresh it after any `pyproject.toml` dependency **or version** change (including release bumps), otherwise CI fails: `docker compose run --rm dev uv lock`
- Update all dependencies to their latest allowed versions: `docker compose run --rm dev uv lock --upgrade`, then rebuild and run all checks.
- Dependabot (`.github/dependabot.yml`) opens monthly update pull requests: Home Assistant test packages, other dev tools, and GitHub Actions separately. Review them before merging; never auto-merge.
- `habluetooth` is excluded from Dependabot because it must match the version Home Assistant pins. When raising `pytest-homeassistant`, set it to the version in Home Assistant's `package_constraints.txt` and refresh `uv.lock`.

All tool configuration lives in `pyproject.toml`, aligned with Home Assistant Core 2026.12+:

- **Formatter & Linter:** `ruff`
  - Check lint: `docker compose run --rm dev ruff check .`
  - Check format: `docker compose run --rm dev ruff format --check .`
  - Auto-fix: `docker compose run --rm dev sh -c "ruff check --fix . && ruff format ."`
  - Google-style docstrings (`D` rules), sorted imports (`I` with `force-sort-within-sections = true`), strict HA import conventions (`dt_util`, `dr`, `er`, `cv`, etc.) and banned APIs (`voluptuous`, `pytz`, `async_timeout`, `__future__.annotations`).
- **Type Checking:** `mypy` (strict mode enabled in `pyproject.toml`)
  - Run: `docker compose run --rm dev mypy custom_components tests`
- **Testing:** `pytest` with **`pytest-homeassistant`** (official HA Core test package — do **not** install `pytest-homeassistant-custom-component`).
  - Run: `docker compose run --rm dev pytest`
  - Update snapshots: `docker compose run --rm dev pytest --snapshot-update`
  - Keep pure API client tests runnable without HA fixtures (`tests/test_api_*.py`), and full HA integration/config-flow/coordinator/entity tests using `hass`, `MockConfigEntry`, and `aiohttp` mocks (`pytest_homeassistant.test_util.aiohttp`).
  - Never hit live IoT Venture servers in automated tests. All fixtures in `tests/fixtures/` must be 100% synthetic.
- **CI Validation:** Every PR/push must pass:
  - `.github/workflows/ci.yaml` (`ruff`, `mypy`, `pytest`)
  - `.github/workflows/hassfest.yaml` (`home-assistant/actions/hassfest`)
  - `.github/workflows/validate.yaml` (`hacs/action` with `category: "integration"`)

---

## 5. Git & Contribution Hygiene

- Write clear, concise commit messages describing **why** a change was made.
- Keep commits focused (e.g., separate API client changes from HA platform changes when practical).
- Create local commits only after explicit user confirmation, and **never** push without asking.
- **NEVER** add `Co-authored-by` trailers or AI attribution footers to commit messages.
- Before finishing any code change: run `docker compose run --rm dev ruff check .`, `docker compose run --rm dev ruff format --check .`, `docker compose run --rm dev mypy custom_components tests`, and `docker compose run --rm dev pytest`.
- Re-verify before every commit that no tokens, emails, serial numbers, or real coordinates were accidentally added.
