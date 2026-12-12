"""The on-screen overlay: a small always-on-top window with four facts about the current session.

    STATE   Recording / Waiting for game / No Practice/Race / Paused / Problem
    BEST    fastest saved lap of the session
    LAPS    valid laps saved in the session
    LAP     the lap being driven: Valid / Invalid (why) / Pit lap / Joined mid-lap

``overlay_rows`` turns a recorder ``Status`` into those rows (pure, tested everywhere);
``Overlay`` draws them with tkinter. It is visible over AC when the game runs windowed or borderless;
exclusive fullscreen can hide any separate window (see README).

Drag it to move it (the position is remembered); right-click to hide it (the tray menu brings it back).
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from recorder.lap_detector import LAP_INVALID, LAP_NONE, LAP_PARTIAL, LAP_PIT, LAP_VALID, format_lap_time
from recorder.service import IDLE, PAUSED, PROBLEM, RECORDING, WAITING, Status

log = logging.getLogger(__name__)

# Tones map to colours in the window. A dark "timing tower" look: the session best is purple, as on
# a race timing screen (purple = fastest of the session), green is good, red is not.
GOOD, BAD, WARN, MUTED, NEUTRAL = "good", "bad", "warn", "muted", "neutral"
COLOURS = {GOOD: "#34d399", BAD: "#f87171", WARN: "#fbbf24", MUTED: "#6b7a90", NEUTRAL: "#e5e9f0"}
BEST_COLOUR = "#c084fc"
BG_TOP, BG_BOTTOM, BORDER, LABEL, DIVIDER, FAINT = "#161d2e", "#0a0e17", "#2a3550", "#6b7a90", "#1f2a40", "#3b4a65"
KEY_COLOUR = "#010203"  # becomes see-through on Windows, which gives the window rounded corners
WIDTH, HEIGHT, RADIUS = 292, 128, 12
POLL_MS = 250
RAISE_EVERY = 8  # polls between re-asserting "on top" (about every 2 s)


def mix(a: str, b: str, t: float) -> str:
    """Blend colour a towards colour b by t (0..1); both are #rrggbb."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


def _rounded(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    """Polygon points of a rounded rectangle (draw with smooth=True)."""
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
            x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


@dataclass(frozen=True)
class Row:
    label: str
    value: str
    tone: str


_STATE = {
    RECORDING: ("Recording", GOOD),
    WAITING: ("Waiting for game", MUTED),
    IDLE: ("No Practice/Race", MUTED),
    PAUSED: ("Paused", WARN),
    PROBLEM: ("Problem: see log", BAD),
}


def lap_row(status: Status) -> tuple[str, str]:
    """(text, tone) for the lap in progress; only meaningful while recording."""
    if status.state != RECORDING or status.lap_state == LAP_NONE:
        return "–", MUTED
    if status.lap_state == LAP_VALID:
        return "Valid", GOOD
    if status.lap_state == LAP_INVALID:
        return f"Invalid · {status.lap_reason}" if status.lap_reason else "Invalid", BAD
    if status.lap_state == LAP_PIT:
        return "Pit lap · not counted", MUTED
    if status.lap_state == LAP_PARTIAL:
        return "Joined mid-lap · not counted", WARN
    return "–", MUTED


def overlay_rows(status: Status) -> list[Row]:
    state_text, state_tone = _STATE.get(status.state, (status.text, MUTED))
    best = format_lap_time(status.session_best_ms) if status.session_best_ms else "–"
    laps = str(status.session_kept) if status.in_session else "–"
    lap_text, lap_tone = lap_row(status)
    return [
        Row("STATE", state_text, state_tone),
        Row("BEST", best, NEUTRAL if status.session_best_ms else MUTED),
        Row("LAPS", laps, NEUTRAL if status.in_session else MUTED),
        Row("LAP", lap_text, lap_tone),
    ]


# -- remembered position -------------------------------------------------------------------------


def load_position(path: Optional[Path], screen: tuple[int, int]) -> Optional[tuple[int, int]]:
    """The saved top-left corner, or None if missing, damaged or off the screen."""
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        x, y = int(data["x"]), int(data["y"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    width, height = screen
    return (x, y) if 0 <= x <= width - 60 and 0 <= y <= height - 40 else None


def save_position(path: Optional[Path], x: int, y: int) -> None:
    if path is None:
        return
    try:
        path.write_text(json.dumps({"x": x, "y": y}), encoding="utf-8")
    except OSError:
        log.warning("could not save the overlay position to %s", path)


# -- the window ----------------------------------------------------------------------------------


class Overlay:
    """A borderless, always-on-top window drawn on one canvas. Call ``step`` regularly from the Tk
    thread (``run`` does). Layout: state line with a glowing dot, the session best in large type,
    then the valid-lap count and a pill for the lap in progress. A strip along the top edge takes the
    colour of the lap (green valid, red invalid), so it reads at a glance."""

    def __init__(
        self,
        get_rows: Callable[[], list[Row]],
        *,
        position_file: Optional[Path] = None,
        on_hide: Optional[Callable[[], None]] = None,
        visible: bool = True,
    ) -> None:
        import tkinter as tk

        if sys.platform == "win32":
            _enable_dpi_awareness()
        self._tk = tk
        self._get_rows = get_rows
        self._position_file = position_file
        self._on_hide = on_hide
        self._polls = 0
        self._shown: list[tuple[str, str]] = []
        self.root = tk.Tk()
        self.root.title("AC Recorder")
        self.root.overrideredirect(True)  # no title bar or border
        self._attribute("-alpha", 0.95)
        rounded = self._attribute("-transparentcolor", KEY_COLOUR)  # Windows only
        self.root.configure(bg=KEY_COLOUR if rounded else BG_BOTTOM)
        self.canvas = tk.Canvas(
            self.root, width=WIDTH, height=HEIGHT, bg=KEY_COLOUR if rounded else BG_BOTTOM,
            highlightthickness=0, bd=0, cursor="fleur",
        )
        self.canvas.pack()
        self._build(rounded)

        self._drag: Optional[tuple[int, int]] = None
        for widget in (self.root, self.canvas):
            widget.bind("<ButtonPress-1>", self._press)
            widget.bind("<B1-Motion>", self._move)
            widget.bind("<ButtonRelease-1>", self._release)
            widget.bind("<Button-3>", self._hide_clicked)

        self.root.update_idletasks()
        screen = (self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        x, y = load_position(position_file, screen) or (40, 40)
        self.root.geometry(f"+{x}+{y}")
        self.visible = visible
        self.step()
        if not visible:
            self.root.withdraw()
        self._keep_on_top()

    # -- drawing -----------------------------------------------------------------------------

    def _build(self, rounded: bool) -> None:
        c = self.canvas
        r = RADIUS if rounded else 0
        # vertical gradient, clipped to the rounded outline; the top rows are the lap colour strip
        self._strip: list[int] = []
        for y in range(HEIGHT):
            inset = r - (r * r - (r - y) ** 2) ** 0.5 if y < r else (r - (r * r - (y - (HEIGHT - 1 - r)) ** 2) ** 0.5 if y > HEIGHT - 1 - r else 0)
            colour = mix(BG_TOP, BG_BOTTOM, y / (HEIGHT - 1))
            line = c.create_line(inset, y, WIDTH - inset, y, fill=colour)
            if y < 3:
                self._strip.append(line)
        if r:
            c.create_polygon(_rounded(0.5, 0.5, WIDTH - 1.5, HEIGHT - 1.5, r), smooth=True, fill="", outline=BORDER)
        else:
            c.create_rectangle(0, 0, WIDTH - 1, HEIGHT - 1, outline=BORDER)

        self._glow = [c.create_oval(0, 0, 0, 0, outline="") for _ in range(2)]
        self._dot = c.create_oval(15, 19, 23, 27, outline="")
        self._state = c.create_text(34, 23, anchor="w", font=("Segoe UI Semibold", 10), fill=COLOURS[MUTED], text="")
        c.create_text(WIDTH - 16, 23, anchor="e", font=("Segoe UI", 7, "bold"), fill=FAINT, text="AC RECORDER")
        c.create_line(16, 40, WIDTH - 16, 40, fill=DIVIDER)
        c.create_text(18, 54, anchor="w", font=("Segoe UI", 7, "bold"), fill=LABEL, text="SESSION BEST")
        self._best = c.create_text(16, 78, anchor="w", font=("Consolas", 26, "bold"), fill=COLOURS[MUTED], text="")
        c.create_text(18, 108, anchor="w", font=("Segoe UI", 7, "bold"), fill=LABEL, text="LAPS")
        self._laps = c.create_text(52, 108, anchor="w", font=("Consolas", 15, "bold"), fill=COLOURS[MUTED], text="")
        self._pill = c.create_polygon(0, 0, 0, 0, smooth=True, fill="", outline="")
        self._lap = c.create_text(0, 108, anchor="e", font=("Segoe UI", 8, "bold"), fill=COLOURS[MUTED], text="")
        self._pulse_on = False

    def _paint(self, rows: list[Row]) -> None:
        by = {row.label: row for row in rows}
        c = self.canvas
        state = by["STATE"]
        tone = COLOURS.get(state.tone, COLOURS[NEUTRAL])
        c.itemconfigure(self._state, text=state.value.upper(), fill=mix(tone, "#ffffff", 0.25) if state.tone != MUTED else tone)
        c.itemconfigure(self._dot, fill=tone)
        self._tone = tone

        best = by["BEST"]
        c.itemconfigure(self._best, text=best.value if best.value != "–" else "–:––.–––",
                        fill=BEST_COLOUR if best.value != "–" else FAINT)
        laps = by["LAPS"]
        c.itemconfigure(self._laps, text=laps.value, fill=COLOURS[laps.tone] if laps.value != "–" else FAINT)

        lap = by["LAP"]
        lap_colour = COLOURS.get(lap.tone, COLOURS[NEUTRAL])
        text = lap.value.upper()
        c.itemconfigure(self._lap, text=text, fill=lap_colour, font=("Segoe UI", 7 if len(text) > 22 else 8, "bold"))
        x2 = WIDTH - 16
        c.coords(self._lap, x2 - 11, 108)
        x1 = c.bbox(self._lap)[0] - 11
        c.coords(self._pill, *_rounded(x1, 96, x2, 120, 11))
        c.itemconfigure(self._pill, fill=mix(BG_BOTTOM, lap_colour, 0.16), outline=mix(BG_BOTTOM, lap_colour, 0.55))
        c.tag_raise(self._lap)
        strip = lap_colour if lap.tone in (GOOD, BAD, WARN) else mix(BG_TOP, tone, 0.6) if state.tone != MUTED else DIVIDER
        for item in self._strip:
            c.itemconfigure(item, fill=strip)
        self._draw_glow(1.0)

    def _draw_glow(self, strength: float) -> None:
        """Soft halo round the state dot; it breathes while recording."""
        cx, cy = 19, 23
        for ring, (radius, weight) in zip(self._glow, ((10, 0.10), (7, 0.22))):
            self.canvas.coords(ring, cx - radius, cy - radius, cx + radius, cy + radius)
            self.canvas.itemconfigure(ring, fill=mix(BG_TOP, self._tone, weight * strength))
        self.canvas.tag_lower(self._glow[0], self._dot)
        self.canvas.tag_lower(self._glow[1], self._dot)

    # -- public ------------------------------------------------------------------------------

    def text(self, label: str) -> str:
        """What is shown for STATE / BEST / LAPS / LAP (used by the tests)."""
        item = {"STATE": self._state, "BEST": self._best, "LAPS": self._laps, "LAP": self._lap}[label]
        return self.canvas.itemcget(item, "text")

    def colour(self, label: str) -> str:
        item = {"STATE": self._dot, "BEST": self._best, "LAPS": self._laps, "LAP": self._lap}[label]
        return self.canvas.itemcget(item, "fill")

    def set_visible(self, visible: bool) -> None:
        if visible == self.visible:
            return
        self.visible = visible
        if visible:
            self.root.deiconify()
            self._keep_on_top()
        else:
            self.root.withdraw()

    def step(self) -> None:
        """Refresh the rows (and now and then re-assert always-on-top)."""
        rows = self._get_rows()
        wanted = [(r.value, r.tone) for r in rows]
        if wanted != self._shown:
            self._shown = wanted
            self._paint(rows)
        if self._shown and self._shown[0][1] == GOOD:  # recording: let the halo breathe
            self._draw_glow(2.2 if self._polls % 4 < 2 else 1.0)
        self._polls += 1
        if self.visible and self._polls % RAISE_EVERY == 0:
            self._keep_on_top()

    def run(self, tick: Callable[[], None]) -> None:
        """Block in the Tk loop; ``tick`` runs every poll (the app uses it to see quit/show requests)."""
        def poll() -> None:
            tick()
            self.step()
            self.root.after(POLL_MS, poll)

        self.root.after(POLL_MS, poll)
        self.root.mainloop()

    def stop(self) -> None:
        self.root.quit()

    def close(self) -> None:
        try:
            self.root.destroy()
        except Exception:  # already gone
            pass

    # -- internals ---------------------------------------------------------------------------

    def _attribute(self, name: str, value) -> bool:
        try:
            self.root.attributes(name, value)
            return True
        except self._tk.TclError:  # e.g. a platform without that attribute
            log.debug("overlay: window attribute %s not supported", name)
            return False

    def _keep_on_top(self) -> None:
        self._attribute("-topmost", True)
        try:
            self.root.lift()
        except self._tk.TclError:
            pass

    def _press(self, event) -> None:
        self._drag = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _move(self, event) -> None:
        if self._drag is not None:
            self.root.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")

    def _release(self, _event) -> None:
        if self._drag is not None:
            self._drag = None
            save_position(self._position_file, self.root.winfo_x(), self.root.winfo_y())

    def _hide_clicked(self, _event) -> None:
        self.set_visible(False)
        if self._on_hide:
            self._on_hide()


def _enable_dpi_awareness() -> None:
    """Crisp text on scaled displays (otherwise Windows stretches the window)."""
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
    except Exception:
        pass
