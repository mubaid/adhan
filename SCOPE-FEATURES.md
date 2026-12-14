# Feature Scope: Play Now, Countdown, Export/Import, Per-Prayer Volume, Rotation, PWA

Status: scoped, not implemented.
Verified against live host: cron jobs, `mpg321`, and the Nginx Proxy Manager vhost for `adhan.ubaid.tk`.

## Decisions (confirmed)

| Question | Decision |
|---|---|
| Volume unit | Keep the current live unit. Cron passes raw integers to `mpg321 -g`: `300` (adhans/zawaal), `199` (surah baqarah). `mpg321` accepts them (exit 0). No unit migration. |
| PWA hosting | Already HTTPS behind Nginx Proxy Manager (`adhan.ubaid.tk` → `192.168.0.175:5001`, Let's Encrypt, force-SSL, HSTS, HTTP/2). Full PWA with service worker. |
| Import behavior | Save settings, then auto-apply cron. Report partial success if apply fails. |
| Rotation | Daily only, deterministic from the date. No state file. |

## Foundation (prerequisite, ~1 day)

Playback resolution currently exists three times: `updateAzaanTimers.build_command()`,
`web_server.build_cron_command()`, and implicitly in `playAzaan.sh`.

- New `playback.py` with `resolve_playback(prayer, settings) -> (audio_path, volume)`.
  Used by the CLI, the web cron builder, Play Now, and rotation.
- Add `schema_version: 1` to `settings_manager.DEFAULTS`; migrate in `load_settings()`.
- Minimal `pytest` suite: `resolve_playback`, `save_settings`, rotation selection.
  The repo currently has no tests.

## 1. Play Now (~0.5 day)

- `POST /api/play {"prayer": "dhuhr"}`: validate against `VALID_PRAYERS`, resolve via
  `resolve_playback`, start `playAzaan.sh` with `subprocess.Popen`, append output to
  `adhan.log`. Return `202`; never block the Flask worker (adhans run 3–5 min).
- Lockfile (`.play.lock`) prevents overlap with cron or double-clicks.
- `POST /api/stop` kills the tracked `mpg321` PID.
- UI: Play/Stop per row on Dashboard and Settings. Confirm before playing.
- Hooks run, matching cron behavior. Document the Quran pause/resume side effect.
- Files: `playback.py`, `web_server.py`, `templates/{dashboard,settings}.html`, JS.
- Risk: unauthenticated root endpoint that runs hooks. Acceptable on the LAN; pair
  with the auth work separately.

## 2. Live countdown (~0.5 day)

- Server passes `next_prayer` and `seconds_until` (computed server-side) to the
  template; client ticks locally. Avoids browser-vs-configured-timezone mismatch.
- At zero: refetch `/api/times`, advance, handle midnight rollover and DST.
- Fix `dashboard()` next-prayer selection: it scans `prayer_keys` in list order, so
  with `iftardua` enabled it reports maghrib first even though iftardua is
  `maghrib - 9 min` (`praytimes.py`). Sort candidates by actual time.
- Files: `web_server.py`, `templates/dashboard.html`, `static/js/dashboard.js`.

## 3. Config export / import (~0.5 day)

- `GET /api/settings/export`: JSON download with `schema_version` and `exported_at`.
- `POST /api/settings/import`: JSON body or multipart upload. Run through existing
  `save_settings()` (validates before writing). On success, immediately call
  `apply_cron_jobs()`. Response: `{success, applied, message, errors}`.
- Partial success is allowed: settings saved but apply failed (e.g. no location).
- Hardening: `save_settings()` joins `audio_files` values to `root_dir` and only
  checks `os.path.exists`, so `"../../etc/passwd"` would pass. Add basename-only
  validation as part of this work.
- Files: `web_server.py`, `settings_manager.py`, `templates/settings.html`.

## 4. Per-prayer volume (~1 day)

- Schema: `volumes: {fajr, imsak, dahwaekubra, dhuhr, asr, maghrib, iftardua,
  isha, surahbaqarah}` becomes canonical.
- Migration in `load_settings()`: seed each prayer from `azaan_volume`, override
  `fajr` from `fajr_volume`, `surahbaqarah` from `surahbaqarah_volume`, and
  `iftardua` from `azaan_volume * 2` (current `VOLUME_MULTIPLIERS` behavior).
- Keep the existing validation range (`-30000..1500`). Do not change units.
- `resolve_playback` reads `volumes[prayer]`; both cron builders call it.
- UI: one numeric field/slider per prayer on Settings.
- Files: `settings_manager.py`, `playback.py`, both entrypoints,
  `templates/settings.html`.
- Edge: legacy configs, volume `0`, import of old keys.

## 5. Reciter rotation (~0.75 day)

- Schema: `rotation: {enabled, mode: "daily", pools: {dhuhr: [...], ...},
  fallback_to: "audio_files"}`. Pools contain filenames already in the repo root.
- Selection: `pool[date.toordinal() % len(pool)]`. Deterministic, so the 03:15
  reschedule and web Apply always agree.
- Resolution at cron-build time in `resolve_playback`; `playAzaan.sh` unchanged.
- UI: multi-select per prayer, validation rejects empty pools and missing files.
- Runtime fallback to `audio_files[prayer]` if the chosen file disappeared.
- Files: `playback.py`, `settings_manager.py`, `templates/settings.html`.

## 6. PWA (~0.75 day)

- `static/manifest.webmanifest` (name, `display: standalone`, theme/background,
  192/512 + maskable icons), registration in `templates/base.html`.
- **Serve the service worker at `/sw` (no `.js` extension)**, with
  `Content-Type: application/javascript`. NPM's `assets.conf` caches `*.js` for
  30 min and strips `Cache-Control`, so `/sw.js` would delay updates.
- Cache the app shell (CSS, JS, icons) and the last `/api/times` response.
  Dashboard shows a stale/offline banner when fetch fails; no offline calculation.
- Cache-bust CSS/JS with a version query string on deploy.
- Files: `static/manifest.webmanifest`, `static/icons/*`, `static/js/sw.js`,
  `templates/base.html`, one Flask route for `/sw`.
- Verified: HTTPS + force-SSL + HSTS are already in place, so no TLS work.

## Order and effort

| Order | Item | Effort | Depends on |
|---|---|---|---|
| 1 | Foundation | 1 d | — |
| 2 | Play Now | 0.5 d | 1 |
| 3 | Live countdown | 0.5 d | — |
| 4 | Export/import (auto-apply) | 0.5 d | 1 |
| 5 | Per-prayer volume | 1 d | 1 |
| 6 | Reciter rotation (daily) | 0.75 d | 1, 5 |
| 7 | PWA | 0.75 d | — |
| | **Total** | **~5 days** | |

## Acceptance criteria

- Play Now starts and stops a chosen prayer; overlapping plays are refused; output
  appears in `adhan.log`.
- Countdown ticks, advances at zero, and picks iftardua before maghrib when enabled.
- Export downloads a valid file; importing it restores settings and rewrites cron.
- Each prayer keeps its own volume after CLI and web Apply, and legacy configs
  migrate without losing values.
- Rotation returns the same file for the same date from both code paths.
- PWA installs over HTTPS, loads the shell offline, and updates the service worker
  without the 30-minute NPM cache delay.
