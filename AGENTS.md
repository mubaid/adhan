# AGENTS.md

Raspberry Pi Adhan clock: a Flask web UI + CLI that calculate prayer times and install cron jobs which play MP3 adhans via `playAzaan.sh`. Runs as root on the Pi (systemd `adhan-web.service`, port 5001).

## Commands

- Web UI: `python3 web_server.py` (or `PORT=8080 python3 web_server.py`); as service: `systemctl restart adhan-web`.
- Recompute times + rewrite cron from CLI: `python3 updateAzaanTimers.py --lat 25.28 --lng 55.36 --method Karachi` (flags optional if `.settings.json` already has values).
- Apply settings to cron from the web UI: `POST /api/apply` (or the Settings page button).
- Audio requires `mpg321`; web server requires `flask`; cron needs `python-crontab` (vendored in `crontab/`).
- Tests: `python3 -m pytest` (runs only `tests/`; vendored `crontab/` tests are excluded via `pytest.ini`). No linter or CI.

## Architecture (non-obvious wiring)

- **`crontab/` is a vendored copy of python-crontab, not the project.** Both entrypoints do `sys.path.insert(0, root_dir + '/crontab')` before `from crontab import CronTab`. Don't edit it; don't add project code there.
- Three shared modules: `praytimes.py` (calculation), `settings_manager.py` (load/save/validate settings, timezone offsets, audio file listing), `web_server.py` (Flask UI + REST API). `health.py` provides read-only checks (player, audio files, audio device, cron, last run, disk, log, clock/NTP); the dashboard card polls `/partials/health` every 60s and `/api/health` returns JSON. Health checks must not modify state.
- Both `updateAzaanTimers.py` (CLI) and `apply_cron_jobs()` in `web_server.py` build playback commands via `playback.build_command()` and `playback.resolve_playback()` (per-prayer `volumes`, legacy key fallback, daily rotation). Change volume/audio/rotation resolution in `playback.py`, not in either entrypoint.
- Canonical settings are `volumes` (per-prayer ints) and `rotation` (`enabled`, `mode='daily'`, `pools`); legacy `fajr_volume`/`azaan_volume`/`surahbaqarah_volume` are kept in sync for compatibility. `settings_manager.load_settings()` migrates missing keys via `_migrate_settings()`.
- Cron jobs are identified by comment `rpiAdhanClockJob` (`strJobComment` / `JOB_COMMENT`) and all removed/recreated on each run: `CronTab(user='root')` → `remove_all(comment=...)` → `write_to_user(user='root')`. Anything touching cron must run as root.
- Daily self-update job runs `updateAzaanTimers.py` at 03:15; log truncation on the 1st of each month. Output goes to `adhan.log` (gitignored).

## Settings

- Source of truth is `.settings.json` (gitignored, created at runtime). Legacy CSV `.settings` is auto-migrated on load (`settings_manager._migrate_from_csv`).
- `settings_manager.DEFAULTS` is the schema; validation lives in `save_settings()` (returns `(ok, errors)`). Valid enums: `VALID_METHODS`, `VALID_ASR_METHODS`, `VALID_PRAYERS`, `VALID_TIMEZONES` (timezones are an explicit allowlist, not any IANA name).
- Volumes are millibels: `1500` loud, `-30000` quiet, `0` default.

## Gotchas

- `praytimes.py` computes `iftardua` as `maghrib - iftardua_offset` (settings key, default 9 minutes, set via `PrayTimes.setIftarduaOffset()`) and custom `dahwaekubra`; prayer names are project-specific (`dahwaekubra`, `iftardua`) and must be kept in sync across `praytimes.py`, `settings_manager.VALID_PRAYERS`, and the `prayer_time_keys` maps in both entrypoints.
- Hooks: executable scripts in `before-hooks.d/` and `after-hooks.d/` run around playback; must be `chmod u+x`.
- `SPEC-*.md` / `IMPLEMENTATION-PLAN.md` describe an unbuilt "Version 2.0" thin-client rewrite, not the current code. Treat current Python code as truth.
