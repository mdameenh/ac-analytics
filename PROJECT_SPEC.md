# Assetto Corsa Personal Analytics

**Version:** 1.2 | **Status:** Release candidate, single repository; overlay added | **Updated:** 2026-12-12

## 1. Purpose

Record my own Assetto Corsa laps (Practice and Race) as individual JSON files, then publish them to a static dashboard for historical analysis. Priority: reliable lap recording. A small always-on-top overlay shows the recorder's status while driving.

## 2. Repository

One repository, two parts, linked by the versioned lap JSON schema (`schema/`, one copy).

| Part | Folders | Runs on | Deploy |
|---|---|---|---|
| Recorder | `recorder/`, `start-recorder.bat`, `docs/` | Windows 11, beside the game | Local: double-click `start-recorder.bat` (creates `.venv` on the first run); no exe |
| Dashboard | `site/`, `data/`, `scripts/build_index.py` | GitHub Pages | GitHub Actions on push |

Shared: `schema/`, `tests/`, `scripts/dev.ps1` and `dev.sh` (one `.venv`), `requirements*.txt`, `.github/workflows/`.

```text
ac-analytics\
  start-recorder.bat  recorder\ site\ data\ schema\ scripts\ tests\ docs\ .github\workflows\ README.md PROJECT_SPEC.md
  data\         (recorder output = what the dashboard reads = what is published)
  logs\         (git-ignored)
```

**Publishing = git push.** The recorder writes straight into `data\`; look at the laps in the local dashboard, delete what you do not want, `git add data`, commit and push. Nothing is published until it is committed. GitHub Actions runs the tests, validates `data\`, builds an index and republishes the site. No backend, API or login service.

**Schema contract**
- `schema/lap.schema.json` and `session.schema.json` are used by both the recorder tests and `scripts/build_index.py`.
- `build_index.py` rejects unsupported `schema_version` values.
- Schema changes bump the version.

## 3. Environment and constraints

- Windows 11, original Assetto Corsa, launched via Content Manager, with Custom Shaders Patch.
- Main car: RSS Formula Hybrid 2026.
- Python recorder (standalone; tray icon plus a small always-on-top overlay).
- Do not modify the AC or Content Manager installation or configuration. Everything runs outside the game and reads shared memory only.
- Incremental development; verify every milestone.

## 4. Architecture

```text
AC (Content Manager) -> Recorder -> local lap JSON (practice/ | race/)
                                          | copy + git push
                                          v
              data/ in the repo -> GitHub Actions (validate + index) -> GitHub Pages
```

- The tray app also serves the dashboard on this computer (R-07): the same `site/` pages, with `index.json` built live from `data/`. GitHub Pages is an optional second way to host the same pages with the committed `data/`; both use `recorder/lapindex.py` to build the index.
- The recorder reads AC shared memory after API and struct versions are verified.
- Recorder components stay separate: shared-memory access, session detection, lap detection, sampling, persistence, UI.
- The static site loads an `index.json` generated at build time, then fetches individual lap files on demand.

## 5. Recorder requirements (`recorder/`)

**R-01 Connection and classification**
- Detect shared-memory availability, connection and disconnection.
- Read session type, track, layout, car and session state.
- Classify automatically as `practice` or `race`; other modes are not recorded.
- Log the raw session-type value.

**R-02 Telemetry** (20 Hz default, configurable)
- Candidate channels: timestamp, speed, RPM, gear, throttle, brake, steering, position/velocity, G-force, wheel speed, suspension, wheel load, tyre temperature/pressure/wear, lap counter, lap times, spline position, validity, fuel, damage.
- Verify each channel's availability, units and update rate in the live game before guaranteeing it.
- Use `null` for unavailable values, never `0`. Document units.
- Measure CPU and data volume at 20 Hz.
- RSS Formula Hybrid 2026-specific channels come later.

**R-03 Lap detection and retention**
- Detect lap start and completion; assign samples to the correct lap.
- Save each completed, valid lap exactly once.
- Discard invalid laps, out-laps and incomplete laps.
- Capture lap and sector times when available.
- Handle pit transitions, restarts, counter resets and game shutdown.
- If no reliable validity signal exists, define a safe policy; never assume valid.

**R-04 Storage**
- Layout: `<practice|race>/YYYY-MM-DD/<track_layout>/session_<id>/{session.json, lap_NNN.json}`.
- Session metadata once per session; one file per retained lap.
- `lap_NNN` is the order saved (not the game's lap number, which is `lap.number`); a session restart starts a new `run` in the same session folder.
- Race uses the same driver-only channels as Practice; no opponent or strategy data.

**R-05 Integrity**
- Temporary file, then atomic move; lap files are never overwritten; stale temp files are swept at start.
- No checkpoint of the in-progress lap: unfinished laps are discarded by policy, so it would never be kept. Completed laps are on disk the moment they finish. (Add it if partial laps are ever wanted.)
- Every lap file has a schema version and unique `session_id` and `lap_id` (`<session_id>-r<run>-l<number>`); the dashboard detects duplicates by `lap_id`.
- Log errors and state transitions.

**R-06 Overlay** (`recorder/overlay.py`)
- A small borderless, always-on-top panel with four rows, refreshed about 4 times per second:
  1. STATE: Recording / Waiting for game / No Practice or Race / Paused / Problem.
  2. BEST: fastest saved lap of the current session (`m:ss.mmm`), `–` if none.
  3. LAPS: number of saved (valid) laps in the current session; `–` outside a session. Resets at session start.
  4. LAP (optional): live state of the current lap: Valid; Invalid (track limits or penalty); Pit lap (not counted); Joined mid-lap (not counted). `–` when not recording. Same heuristic as the recorder's final decision, not the game's own validity flag.
- Look: dark rounded card (rounded corners on Windows only), state dot with halo, session best in large purple type, LAPS count and a coloured pill for the lap state, lap-colour strip along the top edge. Drawn on one tkinter canvas.
- Drag to move (position saved in `overlay-position.json` in the repository folder; ignored if off-screen); right-click hides; tray item "Show overlay" toggles it.
- Config `overlay` (default true) and CLI `--no-overlay`. If tkinter or a display is missing, the app runs tray-only.
- Works over windowed and borderless AC (always-on-top confirmed on the owner's machine with Task Manager). Exclusive fullscreen may hide it; use borderless.
- Implementation: tkinter window in the main thread, pystray icon detached, recorder in a worker thread; pure functions (`overlay_rows`, `lap_row`, `describe`) carry the logic and are unit-tested.

**R-07 Local dashboard** (`recorder/dashboard.py`, `recorder/lapindex.py`)
- Started by the tray app (config `dashboard`, default true; `--no-dashboard`). A small HTTP server on 127.0.0.1 only, port `dashboard_port` (default 8765, next free port if busy, 0 = any).
- Serves `site/`, `/data/...` = the data folder (only `.json` files, nothing outside it) and `/index.json`, rebuilt when a recorded file is added or changed. Files that cannot be used are skipped and logged once; one bad file does not hide the others.
- Requests whose Host is not 127.0.0.1/localhost on this port are refused (guards against DNS rebinding). No data leaves the computer.
- Tray: "Open dashboard" item (also the default action of a click on the icon) opens it in the default browser. The recorder never depends on the dashboard: if it cannot start, recording continues.
- `start-recorder.bat --quiet` (arguments are passed on to the tray app): a start while the recorder runs does nothing and shows no message. Meant for Content Manager's pre-race command.
- Pages (D-01) and the local server share one index builder; CI additionally validates against the JSON Schemas (strict), the local server does not (lenient).

## 6. Dashboard requirements (`site/`, `data/`)

**D-01 Build and validation (CI)**
- On push, validate every lap file against the schema: version, required fields, types, file size and sample count.
- Fail the build with a clear per-file error on malformed or unsupported files.
- Detect duplicate session and lap IDs.
- Generate `index.json` (sessions and lap summaries) and publish to GitHub Pages.

**D-02 Analysis UI**
- Sections: Practice and Race.
- Browse sessions and laps; filter by date, track, layout and car.
- Show best lap, average and top speed of the best lap, an ideal-lap panel (best of each sector over all laps of one track and car, using only laps whose sector times add up to the lap time within 150 ms; optional target lap time, saved in the browser per track, shared over the sectors in the proportions of the best sectors; maths in `site/ideal.js`, tested with node), and a table of the fastest 10 laps of the current filter (always 10 at most, no lap number column, no lap-time progression chart). Laps are compared by colour, up to 3.
- Compare two laps; plot speed, throttle, brake, gear and other channels against distance.
- Show only metrics present in the data; missing optional channels must not break the UI.

## 7. Lap file schema (v1, implemented; details in `docs/laps.md`)

Canonical: `schema/lap.schema.json` and `session.schema.json`. Rows are column-oriented (`columns` names each entry of a row), about 4x smaller than one object per sample (0.6 MB vs 2.4 MB for a 100 s lap with 58 channels).

```json
{
  "schema_version": 1,
  "session": {"session_id": "", "type": "practice", "track": "", "layout": null, "car": "", "started_at": "ISO-8601 UTC"},
  "lap": {"lap_id": "", "number": 3, "run": 1, "lap_time_ms": 128450, "sector_times_ms": [41000, 44000, 43450],
          "sample_count": 2570, "completed_at": "ISO-8601 UTC",
          "validity": {"game_flag": null, "policy": "heuristic_v1", "max_tyres_out": 0, "penalty_added_s": 0.0, "game_best_improved": true}},
  "columns": ["elapsed_ms", "distance_m", "speed_kmh", "rpm", "..."],
  "samples": [[0, 0.0, 120.5, 8500, "..."], [50, 1.7, 122.1, 8620, "..."]]
}
```

Rules:
- `elapsed_ms` is the game's lap timer; `distance_m` is distance along the lap.
- Units are in column names or `session.json` `units`; `null` for unavailable values.
- Identical structure for Practice and Race; no absolute paths; no player name.
- Lap validity is a heuristic (AC has no validity flag); evidence is stored per lap.

## 8. Non-functional requirements

- **Reliability:** survives session changes and unexpected game exit.
- **Low overhead:** no noticeable game impact.
- **Integrity:** no partial files.
- **Testability:** core logic testable with mocked or recorded samples.
- **Traceability:** logs explain missed laps, unsupported channels and connection failures.
- **Privacy:** data stays local until I push it. **GitHub Pages sites are publicly reachable even when the repo is private** (except on Enterprise plans), so published laps are public unless the hosting choice changes (see section 11).
- **Size:** keep the repo well under GitHub's recommended limits (about 1 GB); monitor data growth per lap.

## 9. Milestones

Do not proceed until a milestone's acceptance criteria are demonstrated.

**Recorder**

| ID | Scope | Acceptance |
|---|---|---|
| R0 | Setup: Python, venv, repo; inspect shared-memory API | Environment reproducible; fields mapped to source spec; AC and Content Manager untouched |
| R1 | Diagnostic reader | Connects, reports sensible metadata, live values update, survives game exit and restart; units documented |
| R2 | Session classification | Practice and Race classified correctly; other modes not recorded; restarts detected |
| R3 | Lap detection | Each retained lap detected exactly once; samples correctly assigned; invalid laps, out-laps and pit transitions handled |
| R4 | JSON persistence | One parseable, schema-valid file per lap; atomic writes; no overwrites; crash-safe |
| R5 | Real-session validation | Real Practice and Race sessions match the game's lap count and times; directories correct; same schema |

**Dashboard**

| ID | Scope | Acceptance |
|---|---|---|
| D1 | Static site with local index build: tables, filters, trends, lap comparison | Works from local `data\` files; plots use real data; missing channels tolerated |
| D2 | GitHub Actions: validate, index, deploy to Pages | Push of valid files publishes automatically; malformed or duplicate files fail the build with clear errors |

## 10. Workflow per milestone

1. Agree on scope.
2. Inspect the API or data format first.
3. Implement only that milestone.
4. Run a focused test, plus a live AC test where needed.
5. Compare output with the game.
6. Record results and decisions here.

## 11. Decisions and open questions

**Decided**
- Python recorder; static dashboard on GitHub Pages; publishing by git push; one repository (merged from the former `ac-recorder` and `ac-dashboard`).
- No backend API or authentication service. The only server is the optional localhost one inside the tray app (R-07).
- GitHub Pages hosts the dashboard and whatever is in `data/`; the recorder is never hosted. An empty `data/` publishes the dashboard alone.
- Telemetry from AC shared memory (verified first); automatic Practice and Race classification only.
- One JSON file per retained lap plus `session.json`; 20 Hz configurable; invalid laps and out-laps discarded.
- Race uses the same driver-only channels as Practice.
- On-screen display is an external always-on-top overlay with four rows (R-06). An in-game AC app was considered and dropped for now.
- The recorder can be started from Content Manager's pre-race command (`start-recorder.bat --quiet`), entered by the owner in Content Manager's settings; nothing in Content Manager or AC is changed by the repository. A stop script with a self-closing dashboard was built and removed again (2026-12-14): the owner does not want a background process that outlives the recorder. The recorder is closed from the tray.

**Open**
- Privacy: accept public lap data on GitHub Pages, or use a host with access control (for example Cloudflare Pages with Access) while keeping the same static design?
- Which shared-memory package?
- Which channels are reliable for RSS Formula Hybrid 2026?
- Add a small `publish` helper (`git add data`, commit, push)?

**Status:**
- R0 to R2: verified against the real game (Spa, RSS Formula Hybrid 2026, Practice).
- R3 to R5: run on a real Practice session: 3 laps kept (2:15.371 standing start, 2:05.652, 2:03.942), 1 discarded for track limits, 0 validation errors, per-sector times. Race not yet run.
- D1 (Practice tab only): built and checked in a browser on the real laps (desktop, phone, light, dark). D2 (GitHub Actions workflow) is written but not yet run on GitHub. The tray app, `start-recorder.bat` and `dev.ps1` have been tested only as far as a Linux sandbox allows (about 290 tests with a simulated game; the batch file only by structure tests); the overlay was additionally run under Xvfb with the simulator (`-topmost` could not be checked there). All of it must be run once on Windows with the real game.
- RSS-specific channels skipped.

**Decided in recent steps**
- Lap rules (recorder): the game decides what a lap is; kept unless pit lane, too short, no lap time, recorder joined mid-lap (first sample more than 5 s in), samples do not reach the game's lap time, or the validity heuristic (more than 2 tyres out, penalty added). Timer glitches at lap edges are trimmed, not discarded. Every discard is listed with a reason in `session.json`.
- Restarts: normally seen as the lap counter dropping. A restart during lap 1 leaves the counter at 0, so the lap detector also treats a lap timer that jumps back more than 1 s and then keeps running (5 samples, counter unchanged) as a restart: the old lap is discarded as `session_restart`, the run number and `restarts` count increase, and the live LAP row starts clean (fix for a restarted lap 1 showing the old invalid flag).
- Cleanup (2026-12-14): the command-line diagnostics (`recorder.main`: record, validate, monitor, sample, snapshot, channels), the data validator (`validate.py`), the generated `docs/channels.md` and the sampling statistics were removed: the tray app is the only way to run the recorder (`python -m recorder` = the tray app). Schema and file checks live in `scripts/build_index.py` (CI) and `tests/oracle.py` (tests). R1/R4's "report" tooling is therefore gone; the channel list is `recorder/channels.py`.
- Sectors (2026-12-13): a track whose game skips a sector (index 0 -> 2) gets the missing one as lap time minus the other two (recorder and index builder, `recorder/sectors.py`). Gear: the game reports neutral for 1-2 samples in a shift; the dashboard leaves those out (`site/clean.js`), raw files are untouched. Stats row stays four across down to 860 px.
- Tray app: `pystray` + Pillow, one thread records, one icon (grey waiting, green recording, ring paused, orange problem). Menu: two status lines, Pause/Resume, Open dashboard (click on the icon), Show overlay (checked), Open data folder, Open log, Quit. Single instance (named mutex). Laps (`data/`), logs and an optional `ac-recorder.json` live in the repository folder. Started by `start-recorder.bat` (`pythonw`, no console). The exe packaging was dropped (2026-12-12): it needed copying build results out of the repository. No installer, no autostart.
- Single repository (2026-12-11): easier to maintain now that the interfaces are stable. One `schema/`, one `.venv`, one test run, one workflow. The recorder's default output folder is `data/` again (2026-12-12): what is recorded is where the dashboard and git expect it, and nothing is published until committed.
- Dashboard build tests run on a small fixed fixture (`tests/fixtures/`), never on `data/`, so growing the data cannot break them; bad real data fails the build step (`scripts/build_index.py`) instead.
- Dev environment (one venv): `scripts/dev.ps1` (dot-sourced) and `scripts/dev.sh` (sourced) create `.venv`, install requirements when they change, and activate it. The recorder core has no runtime dependencies; the tray needs `pystray` and `Pillow`; the dashboard build needs `jsonschema`.
- Dashboard baseline is the user-supplied version (static site, `scripts/build_index.py` writes a generated, uncommitted `index.json`; the workflow assembles `_site`), cleaned and polished: readable code, schema validation against a copy of the recorder schemas, top speed computed at build time, self-hosted fonts (no third-party requests), top bar instead of a sidebar, charts sized to their container so they stay legible on phones, compare up to 3 laps (colour-blind-safe lap colours), shared cursor from any chart, live meters and track-map dots, touch support.
- The more featureful earlier dashboard (lap A/B delta, zoom, extra channels, URL-hash state) was not adopted; its parts can be ported on request.
- Delta (if ported) is computed on distance from the game lap timer; the last sample of every lap lies past the line (distance wraps to ~0) and must be dropped.
- Column-oriented lap files; `lap_NNN` is save order; restarts are runs within the same session.

**Open for the live test**
- Whether race lap 1 from the grid is counted by the game, and whether it is kept.
- Content Manager: the exact name of its pre-race command field and whether it runs a `.bat` directly.
- Lap 2 of the real session was kept with 2 tyres out (the limit): compare with the game's own validity.
- Whether the tyres-out heuristic matches the game's own invalidation, and what `penalties_enabled` reads.
- Sector times: resolved, the game reports per-sector times (they sum to the lap time).
- Real file size per lap (affects GitHub Pages: its 1 GB limit applies to the published site, uncompressed, roughly 1500 laps at 0.6 MB; git itself stores about 5x less).

**Next (baseline):** on Windows, check the overlay over AC (windowed/borderless) and its live lap state against the game's own invalid flag; double-click `start-recorder.bat` (first run sets up `.venv`) and record one real session; push the repository to GitHub and confirm the first deployment; run a Race session; then Race tab and tweaks to the Practice tab from real use. Possible later: steering unit, privacy decision (public Pages vs access control).
