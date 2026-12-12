"""Tests for the local dashboard server (recorder/dashboard.py) on a copy of the fixture recordings."""

import http.client
import json
import logging
import shutil
import socket
from pathlib import Path

import pytest

from recorder.dashboard import DashboardServer, default_site_dir

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "data"


@pytest.fixture
def recordings(tmp_path):
    target = tmp_path / "recordings"
    shutil.copytree(FIXTURE, target)
    return target


@pytest.fixture
def server(recordings):
    srv = DashboardServer(default_site_dir(), recordings, port=0)
    assert srv.start()
    yield srv
    srv.stop()


def get(server, path, *, host=None, method="GET"):
    """A raw request, so odd paths reach the server unchanged."""
    port = int(server.url.rstrip("/").rsplit(":", 1)[1])
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest(method, path, skip_host=True)
    conn.putheader("Host", host or f"localhost:{port}")
    conn.endheaders()
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, dict(resp.getheaders()), body


def test_the_site_is_the_bundled_dashboard():
    assert (default_site_dir() / "index.html").is_file()


def test_serves_the_dashboard_pages_with_usable_content_types(server):
    status, headers, body = get(server, "/")
    assert status == 200 and headers["Content-Type"].startswith("text/html") and b"<title>" in body
    assert get(server, "/app.js")[1]["Content-Type"].startswith("text/javascript")
    assert get(server, "/styles.css")[1]["Content-Type"].startswith("text/css")
    font = next((default_site_dir() / "fonts").glob("*.woff2")).name
    assert get(server, f"/fonts/{font}")[1]["Content-Type"] == "font/woff2"
    assert get(server, "/", method="HEAD")[2] == b""


def test_index_json_is_built_from_the_recordings(server):
    status, headers, body = get(server, "/index.json")
    index = json.loads(body)
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert len(index["sessions"]) == 1 and len(index["laps"]) == 3
    assert all(lap["file"].startswith("data/practice/") for lap in index["laps"])


def test_every_lap_in_the_index_can_be_fetched(server):
    for lap in json.loads(get(server, "/index.json")[2])["laps"]:
        status, headers, body = get(server, "/" + lap["file"])
        assert status == 200 and headers["Content-Type"].startswith("application/json")
        assert json.loads(body)["lap"]["lap_id"] == lap["lap_id"]


def test_a_new_lap_appears_without_restarting(server, recordings):
    lap_files = sorted(recordings.glob("practice/**/lap_*.json"))
    held_back = lap_files[-1].read_bytes()
    lap_files[-1].unlink()
    assert len(json.loads(get(server, "/index.json")[2])["laps"]) == 2
    lap_files[-1].write_bytes(held_back)
    assert len(json.loads(get(server, "/index.json")[2])["laps"]) == 3


def test_a_broken_file_is_skipped_and_reported_once(server, recordings, caplog):
    session = next(recordings.glob("practice/**/session.json")).parent
    (session / "lap_099.json").write_text("{not json")
    with caplog.at_level(logging.WARNING, logger="recorder.dashboard"):
        for _ in range(2):
            assert len(json.loads(get(server, "/index.json")[2])["laps"]) == 3
    assert len([r for r in caplog.records if "lap_099" in r.getMessage()]) == 1


def test_a_missing_recordings_folder_gives_an_empty_dashboard(tmp_path):
    srv = DashboardServer(default_site_dir(), tmp_path / "nothing-here", port=0)
    assert srv.start()
    try:
        index = json.loads(get(srv, "/index.json")[2])
        assert index["sessions"] == [] and index["laps"] == []
    finally:
        srv.stop()


@pytest.mark.parametrize("path", [
    "/data/../../etc/passwd", "/data/%2e%2e/%2e%2e/etc/passwd", "/../README.md", "/%2e%2e/README.md",
    "/data/..%5c..%5cREADME.md", "/data/practice/../../../ac-recorder.json",
])
def test_nothing_outside_the_dashboard_and_recordings_is_served(server, path):
    status, _, body = get(server, path)
    assert status == 404 and b"recordings" not in body


def test_only_json_files_are_given_out_from_the_recordings(server, recordings):
    (recordings / "secret.txt").write_text("hello")
    (recordings / "practice" / "notes.txt").write_text("hello")
    assert get(server, "/data/secret.txt")[0] == 404
    assert get(server, "/data/practice/notes.txt")[0] == 404
    assert get(server, "/data/practice")[0] == 404  # a folder


def test_requests_for_other_host_names_are_refused(server):
    assert get(server, "/index.json", host="evil.example:80")[0] == 403
    assert get(server, "/index.json", host="localhost")[0] == 403  # wrong port
    assert get(server, "/index.json")[0] == 200


def test_listens_on_this_computer_only(server):
    assert server._server.server_address[0] == "127.0.0.1"


def test_a_busy_port_moves_to_the_next_one(recordings):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    busy = blocker.getsockname()[1]
    srv = DashboardServer(default_site_dir(), recordings, port=busy)
    try:
        assert srv.start()
        assert srv.url != f"http://localhost:{busy}/" and get(srv, "/")[0] == 200
    finally:
        srv.stop()
        blocker.close()


def test_does_not_start_without_dashboard_pages(tmp_path, recordings):
    srv = DashboardServer(tmp_path, recordings, port=0)
    assert srv.start() is False and srv.url is None


def test_stop_closes_the_port_and_can_be_repeated(recordings):
    srv = DashboardServer(default_site_dir(), recordings, port=0)
    assert srv.start()
    url_port = int(srv.url.rstrip("/").rsplit(":", 1)[1])
    srv.stop()
    srv.stop()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", url_port), timeout=1)
