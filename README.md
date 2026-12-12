# AC Analytics

Personal Assetto Corsa lap analytics in one repository:

- **Recorder** (`recorder/`): a small Windows tray app with an always-on-top status overlay that reads AC's shared memory and saves every
  kept lap as a JSON file. It never touches the game or Content Manager and never reads or stores the
  player name.
- **Dashboard** (`site/`): a static web page (plain HTML, CSS and JS, no framework, no backend) that
  shows those laps: best-lap, average and top speed, a sortable lap table, telemetry charts for up to three laps
  compared over distance, and a track map. Practice only for now; Race is marked "soon".

The recorder serves the dashboard on your own computer while it runs (below), so nothing has to be
published to look at your laps. Publishing to GitHub Pages is optional and is a `git push`: the laps in `data/` are validated and deployed to GitHub Pages by the
workflow in `.github/workflows/pages.yml`.

```
start-recorder.bat   double-click to start the recorder (tray icon, overlay, local dashboard)
recorder/    the recorder: connection, session and lap detection, JSON writer, tray app, command line
site/        the dashboard (index.html, styles.css, app.js, fonts/)
data/        the recorded laps (written by the recorder, read by the dashboard, published when you commit them)
schema/      JSON Schemas of the lap and session files (one copy, used by both parts)
scripts/     dev.ps1 / dev.sh (development environment), build_index.py (validate data/)
docs/        recorder notes: channels.md (generated), laps.md (lap rules, file format, crash safety)
tests/       all tests (the dashboard build tests use tests/fixtures/, never data/)
```

## Set up

```powershell
. .\scripts\dev.ps1        # PowerShell: creates .venv, installs requirements, activates it (leading dot!)
python -m pytest -q        # all tests
```

```bash
source scripts/dev.sh      # bash / Git Bash / WSL / Linux: the same
```

Both scripts install again only when `requirements*.txt` changes. If PowerShell blocks the script:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. Python 3.10 or newer is needed.

## Record laps (Windows 11)

Double-click **`start-recorder.bat`** in the repository folder. The first run sets up a private Python
environment (`.venv`) and installs the two requirements (needs Python 3.10 or newer and internet; a
console window shows the progress). After that it starts at once, with no console window. A status
light appears near the clock (click the `^` if it is hidden):

| Icon | Meaning |
|---|---|
| grey | waiting for Assetto Corsa, or the game has no Practice/Race session |
| green | recording |
| grey ring | paused by you |
| orange | something went wrong (a lap could not be saved, or the recorder stopped): see the log |

Right-click for the menu: two status lines, **Pause / Resume recording**, **Open dashboard**, **Show overlay**, **Open data folder**,
**Open log file**, **Quit** (Quit closes the open session cleanly). Only one recorder runs at a time.

Laps go to **`data\`** in the repository, the log to `logs\recorder.log`. So what you record is already
where the dashboard and git expect it: see "Publish laps" below. To change settings (sample rate, lap
rules, folders), copy `ac-recorder.example.json` to `ac-recorder.json` (same folder) and edit it.
Laps from before this change are in `recordings\`; move their `practice\` folders into `data\`.

### Dashboard on your computer

While the tray app runs it also serves the dashboard at `http://localhost:8765/` (this computer only;
nothing leaves it). Click the tray icon, or choose **Open dashboard**, to open it in your default
browser. It reads the `data\` folder directly, so a new lap appears after you reload the page.
If port 8765 is taken, the next free one is used (the log file says which). Turn it off with
`"dashboard": false` or `--no-dashboard`; change the port with `"dashboard_port"` in `ac-recorder.json`.

### Overlay

A small always-on-top panel (dark, rounded, with a coloured strip along its top edge that turns green for a valid lap and red for an invalid one; the session best is shown in purple, like a race timing screen) shows four things while you drive:

| Row | Shows |
|---|---|
| STATE (top, with a glowing dot) | Recording, Waiting for game, No Practice/Race, Paused, or Problem |
| BEST | fastest saved lap of this session (`–` until the first lap is saved) |
| LAPS | number of saved (valid) laps in this session (`–` outside a session; resets when a new session starts) |
| LAP (pill, bottom right) | the lap you are driving now: **Valid**, **Invalid · track limits** / **penalty**, **Pit lap · not counted**, **Joined mid-lap · not counted**, or `–` |

Drag it to move it (the position is remembered in `overlay-position.json` in the repository folder), right-click
to hide it, and bring it back with **Show overlay** in the tray menu. Turn it off with
`"overlay": false` in `ac-recorder.json` or start with `--no-overlay`.

The LAP row uses the same rules as the recorder (more than 2 tyres out, or a penalty), not AC's own
validity flag, so it can differ from the game. The overlay stays on top of windowed and borderless
AC; exclusive fullscreen may hide it, so use borderless (Content Manager: Settings, Video, Fullscreen
off). It needs tkinter, which ships with python.org Python on Windows; if it
is missing the app runs tray-only.

From source, without the tray (diagnostics):

```powershell
python -m recorder.tray                      # the tray app
python -m recorder.main record               # record to .\data (Ctrl+C to stop), one line per lap
python -m recorder.main validate data       # check files, list laps per session with discard reasons
python -m recorder.main monitor              # connection + Practice/Race classification
python -m recorder.main snapshot             # key values once
python -m recorder.main sample --seconds 60 --out logs\diag\run1.jsonl   # 20 Hz diagnostics
python -m recorder.main channels
```

`record` options: `--data-dir`, `--rate`, `--seconds`, `--config file.json`. Every command accepts
`--simulate practice|race|qualify|restart|exit` to run against a fake game on any OS.

## Publish laps (optional)

GitHub Pages hosts the **dashboard** (`site/`) and the laps in `data/`; the recorder is not part of what
is hosted. To host only the dashboard without any laps, leave `data/` empty.

1. Look at your laps in the local dashboard first (tray icon). Delete the session folders you do not
   want to publish; nothing is pushed until you commit it.
2. `python scripts\build_index.py` (optional) validates `data\` and fails with the file name if
   anything is wrong; the workflow does the same.
3. `git add data`, commit, push. The workflow runs the tests, validates `data/` and deploys. In the
   repository, set Settings → Pages → Source to **GitHub Actions** once.

**Everything under `data/` becomes public.** GitHub Pages sites are public even for private repositories
(unless your plan offers private Pages). Lap files hold the car, track and driving inputs; the player
name is never stored. Check what you commit.

## Why was my lap discarded?

`python -m recorder.main validate data` prints each discarded lap with its reason and the numbers
behind it, e.g. `partial_lap (the recorder's first sample is 45050 ms into the lap ...)`. The tray menu
shows the last lap's outcome and `logs\recorder.log` has every decision. The rules are in `docs/laps.md`;
the ones you will see in normal use:

- `pit_lane`: out-laps, in-laps and stops.
- `partial_lap`: the recorder started more than 5 s into that lap.
- `track_limits` / `penalty`: the validity heuristic (more than 2 tyres out, or a penalty).

## Tests

`python -m pytest -q` runs everything. The dashboard build tests use a small fixed session in
`tests/fixtures/`, so adding laps to `data/` never changes a test result; malformed real data is
rejected by `scripts/build_index.py` (also run by the workflow before deploying).

## Known limits

- Lap validity is a heuristic (AC has no validity flag); see `docs/laps.md`.
- Race lap 1 from the grid, and the units of steering, tyre wear, damage and G-axes, have not been
  checked against the real game.
- Game exit is detected indirectly (packets stop and the mapping can no longer be re-opened); session
  restarts are detected by the lap counter dropping.
- The dashboard has no Race section yet.
