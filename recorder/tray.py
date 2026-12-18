"""AC Recorder tray application: starts recording and lives in the notification area.

    start-recorder.bat                      double-click (Windows; sets itself up on the first run)
    python -m recorder.tray                 the same from a terminal

The menu is deliberately small: two status lines, pause/resume, open the dashboard, show/hide the
overlay, open the data folder, open the log, quit. The dashboard is a small web server on this
computer only (``recorder.dashboard``); "Open dashboard" shows it in the default browser, and so does
a click on the icon. Turn it off with ``"dashboard": false`` or ``--no-dashboard``. The icon is grey while it waits for the game, green while
recording, a ring while paused and orange when something went wrong. A small always-on-top overlay
(``recorder.overlay``) shows the session's fastest lap, valid laps saved, the app state and whether
the current lap is valid; it can be turned off with ``"overlay": false`` or ``--no-overlay``.

Laps go to ``data\\`` and the log to ``logs\\`` in the current folder (the repository, when started
with start-recorder.bat). An optional ``ac-recorder.json`` in the same place overrides the settings (see
``recorder.config.Config``).
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Callable, Optional

from recorder import __version__
from recorder.config import Config
from recorder.service import IDLE, PAUSED, PROBLEM, RECORDING, WAITING, RecorderService, Status

log = logging.getLogger("recorder.tray")

APP_NAME = "AC Recorder"
CONFIG_NAME = "ac-recorder.json"
OVERLAY_POSITION_NAME = "overlay-position.json"
MUTEX_NAME = "Local\\ACRecorderSingleInstance"
REFRESH_SECONDS = 1.0

_COLOURS = {
    WAITING: (140, 148, 160),
    IDLE: (140, 148, 160),
    RECORDING: (46, 184, 114),
    PAUSED: (140, 148, 160),
    PROBLEM: (240, 140, 50),
}


# -- paths and files -----------------------------------------------------------------------------


def base_dir() -> Path:
    """Where data, logs and the optional config live: the current folder (the repository)."""
    return Path.cwd()


def resolve(path: str | Path, base: Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else base / p


def open_path(path: Path) -> None:
    """Open a file or folder with the system's default application."""
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def setup_logging(log_dir: Path, level: str) -> Path:
    """Log to a rotating file only: the packaged app has no console (sys.stderr can be None)."""
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "recorder.log"
    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(handler)
    return path


# -- one instance only ---------------------------------------------------------------------------


class SingleInstance:
    """A named Windows mutex: two recorders would write into the same session folders."""

    def __init__(self, kernel32=None) -> None:
        self._handle = None
        self.acquired = True
        if sys.platform != "win32" and kernel32 is None:
            return  # nothing to guard on other systems (development only)
        if kernel32 is None:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        self._kernel32 = kernel32
        self._handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        self.acquired = bool(self._handle) and kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None


def message_box(title: str, text: str) -> None:
    """Tell the user something when there is no console (a startup error, a second instance)."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)  # type: ignore[attr-defined]
    else:
        print(f"{title}: {text}", file=sys.stderr)


# -- the icon ------------------------------------------------------------------------------------


def make_icon_image(state: str, size: int = 64):
    """A round status light on a dark tile. Paused is drawn as a ring, everything else filled."""
    from PIL import Image, ImageDraw

    scale = 4  # draw large, then shrink: smooth edges at 16 px
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([0, 0, big - 1, big - 1], radius=big // 5, fill=(24, 28, 34, 255))
    colour = _COLOURS.get(state, _COLOURS[WAITING]) + (255,)
    margin = big // 4
    box = [margin, margin, big - margin, big - margin]
    if state == PAUSED:
        draw.ellipse(box, outline=colour, width=big // 10)
    else:
        draw.ellipse(box, fill=colour)
    return image.resize((size, size), Image.LANCZOS)


# -- the tray ------------------------------------------------------------------------------------


def build_menu(service: RecorderService, *, on_open_data: Callable[[], None],
               on_open_log: Callable[[], None], on_quit: Callable[[], None],
               overlay_shown: Optional[Callable[[], bool]] = None,
               on_toggle_overlay: Optional[Callable[[], None]] = None,
               on_open_dashboard: Optional[Callable[[], None]] = None):
    """The context menu. Text is computed when the menu opens, so it is always current.
    The overlay and dashboard items are only offered when there is an overlay / a dashboard."""
    import pystray
    from pystray import MenuItem as Item

    def first(_item) -> str:
        return service.status().text

    def second(_item) -> str:
        return service.status().detail

    def toggle_text(_item) -> str:
        return "Pause recording" if service.running else "Resume recording"

    overlay_items = []
    if overlay_shown is not None and on_toggle_overlay is not None:
        overlay_items.append(Item("Show overlay", lambda icon, item: on_toggle_overlay(),
                                  checked=lambda item: overlay_shown()))
    dashboard_items = []
    if on_open_dashboard is not None:  # default=True: a click on the icon does this
        dashboard_items.append(Item("Open dashboard", lambda icon, item: on_open_dashboard(), default=True))
    return pystray.Menu(
        Item(first, None, enabled=False),
        Item(second, None, enabled=False),
        pystray.Menu.SEPARATOR,
        Item(toggle_text, lambda icon, item: service.toggle()),
        *dashboard_items,
        *overlay_items,
        Item("Open data folder", lambda icon, item: on_open_data()),
        Item("Open log file", lambda icon, item: on_open_log()),
        pystray.Menu.SEPARATOR,
        Item("Quit", lambda icon, item: on_quit()),
    )


class Controls:
    """Requests that cross threads: the tray menu (its own thread) and the window loop."""

    def __init__(self, show_overlay: bool) -> None:
        self.quit = threading.Event()
        self.show_overlay = show_overlay


def make_overlay(service: RecorderService, controls: Controls, position_file: Path):
    """The overlay window, or None when tkinter or a display is missing (the tray still works)."""
    try:
        from recorder.overlay import Overlay, overlay_rows

        return Overlay(
            lambda: overlay_rows(service.status()),
            position_file=position_file,
            on_hide=lambda: setattr(controls, "show_overlay", False),
            visible=controls.show_overlay,
        )
    except Exception:
        log.exception("the overlay could not be created; continuing with the tray icon only")
        return None


def run_tray(service: RecorderService, data_dir: Path, log_path: Path, *,
             overlay: bool = False, position_file: Optional[Path] = None,
             dashboard_url: Optional[str] = None) -> None:
    """Show the tray icon (and the overlay) and block until Quit. Recording runs on its own thread."""
    import pystray

    controls = Controls(show_overlay=overlay)
    window = make_overlay(service, controls, position_file) if overlay else None
    icon: pystray.Icon

    def quit_app() -> None:
        controls.quit.set()
        if window is None:  # no window loop to notice: stop the icon here
            icon.visible = False
            icon.stop()

    def open_data() -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        open_path(data_dir)

    def open_log() -> None:
        if log_path.exists():
            open_path(log_path)

    def toggle_overlay() -> None:
        controls.show_overlay = not controls.show_overlay

    def open_dashboard() -> None:
        if dashboard_url and not webbrowser.open(dashboard_url):
            log.warning("no default browser found; open %s yourself", dashboard_url)

    status = service.status()
    icon = pystray.Icon(
        "ac-recorder", make_icon_image(status.state), f"{APP_NAME}: {status.text}",
        menu=build_menu(
            service, on_open_data=open_data, on_open_log=open_log, on_quit=quit_app,
            overlay_shown=(lambda: controls.show_overlay) if window else None,
            on_toggle_overlay=toggle_overlay if window else None,
            on_open_dashboard=open_dashboard if dashboard_url else None,
        ),
    )

    def refresh() -> None:
        shown: Optional[tuple[str, str]] = None
        while not controls.quit.wait(REFRESH_SECONDS):
            s = service.status()
            key = (s.state, s.text)
            if key != shown:
                shown = key
                icon.icon = make_icon_image(s.state)
                icon.title = f"{APP_NAME}: {s.text}"[:127]  # Windows tooltips cap at 127 characters
                icon.update_menu()

    def setup(_icon) -> None:
        _icon.visible = True
        threading.Thread(target=refresh, name="tray-refresh", daemon=True).start()

    if window is None:
        icon.run(setup)  # blocks until Quit
        return

    # The window loop owns this thread; the icon runs beside it.
    icon.run_detached(setup)
    try:
        def tick() -> None:
            if controls.quit.is_set():
                window.stop()
            else:
                window.set_visible(controls.show_overlay)

        window.run(tick)
    finally:
        controls.quit.set()
        icon.visible = False
        icon.stop()
        window.close()


def start_dashboard(config: Config, data_dir: Path):
    """The local dashboard server, or None if it could not start (the recorder does not depend on it)."""
    try:
        from recorder.dashboard import DashboardServer, default_site_dir

        server = DashboardServer(default_site_dir(), data_dir, config.dashboard_port)
        return server if server.start() else None
    except Exception:
        log.exception("the dashboard could not be started; continuing without it")
        return None


# -- entry point ---------------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="ACRecorder", description="Record Assetto Corsa laps from the tray.")
    parser.add_argument("--data-dir", help="where to write laps (default: data in the current folder)")
    parser.add_argument("--config", help=f"settings file (default: {CONFIG_NAME} next to the program, if present)")
    parser.add_argument("--no-overlay", action="store_true", help="do not show the always-on-top status window")
    parser.add_argument("--no-dashboard", action="store_true", help="do not serve the dashboard on this computer")
    parser.add_argument("--quiet", action="store_true",
                        help="if the recorder is already running, do nothing (no message): for Content Manager's start command")
    parser.add_argument("--simulate", help=argparse.SUPPRESS)  # development: fake game instead of the real one
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    base = base_dir()
    try:
        config_path = Path(args.config) if args.config else base / CONFIG_NAME
        config = Config.from_file(config_path) if config_path.exists() else Config()
    except (OSError, ValueError) as exc:
        message_box(APP_NAME, f"Could not read the settings file:\n{exc}")
        return 2

    data_dir = resolve(args.data_dir or config.data_dir, base)
    log_dir = resolve(config.log_dir, base)
    log_path = setup_logging(log_dir, config.log_level)
    log.info("%s %s starting; data %s", APP_NAME, __version__, data_dir)

    guard = SingleInstance()
    if not guard.acquired:
        if args.quiet:
            log.info("already running; nothing to do")
            return 0
        message_box(APP_NAME, "AC Recorder is already running (look for its icon near the clock).")
        return 1

    backend_factory = None
    if args.simulate:
        from recorder.simulator import SimulatedBackend

        backend_factory = lambda: SimulatedBackend(args.simulate, lap_time_s=15.0)  # noqa: E731
        config = config.with_overrides(min_lap_time_ms=5000)
    from recorder.ac_shared_memory import WindowsBackend

    service = RecorderService(config, data_dir, backend_factory=backend_factory or WindowsBackend)
    service.start()
    dashboard = start_dashboard(config, data_dir) if config.dashboard and not args.no_dashboard else None
    try:
        run_tray(service, data_dir, log_path,
                 overlay=config.overlay and not args.no_overlay,
                 position_file=base / OVERLAY_POSITION_NAME,
                 dashboard_url=dashboard.url if dashboard else None)
    except Exception as exc:
        log.exception("tray failed")
        message_box(APP_NAME, f"The tray icon failed:\n{type(exc).__name__}: {exc}\n\nSee {log_path}")
        return 1
    finally:
        if dashboard:
            dashboard.stop()
        service.stop()
        guard.release()
        log.info("%s stopped; saved %d, discarded %d", APP_NAME, service.kept, service.discarded)
    return 0


def run(argv: Optional[list[str]] = None) -> None:
    """Run and exit for good. A tray library may leave a non-daemon thread behind after a
    failure, and a windowed program with no icon and no console would then hang unseen."""
    code = main(argv)
    logging.shutdown()
    sys.stdout and sys.stdout.flush()
    sys.stderr and sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    run()
