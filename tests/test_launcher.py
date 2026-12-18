"""start-recorder.bat cannot run here (it is for Windows); these checks catch the mistakes that can be seen in the text."""

import re
from pathlib import Path

BAT = Path(__file__).resolve().parents[1] / "start-recorder.bat"


def text() -> str:
    return BAT.read_bytes().decode("ascii")  # plain ASCII: cmd.exe reads it in the console code page


def test_uses_windows_line_endings():
    raw = BAT.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n") and b"\r\n" in raw  # LF-only files break goto/labels in cmd


def test_every_goto_has_a_label():
    body = text()
    labels = set(re.findall(r"^:(\w+)", body, re.M)) | {"eof"}
    targets = re.findall(r"goto :?(\w+)", body, re.I)
    assert targets and set(targets) <= labels, set(targets) - labels


def test_starts_the_tray_app_without_a_console_from_the_repository_folder():
    body = text()
    assert 'cd /d "%~dp0"' in body
    assert re.search(r'start "" "\.venv\\Scripts\\pythonw\.exe" -m recorder\.tray', body)
    assert "requirements.txt" in body and "requirements-dev" not in body  # only what the app needs


def test_a_missing_python_is_explained_not_silent():
    body = text()
    assert "python.org" in body and re.search(r"^:no_python\r?\n(?:.*\r?\n)*?pause", body, re.M)


def test_the_tray_start_passes_its_arguments_on():
    assert re.search(r"recorder\.tray %\*", text())  # start-recorder.bat --quiet
