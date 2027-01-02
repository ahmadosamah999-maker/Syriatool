"""Tests for the fast multi-connection resumable in-app updater."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import threading
from pathlib import Path

import pytest

from sryatool.core.app_updater import (
    AppUpdateError,
    UpdateCancelled,
    check_and_download_update,
    download_fast,
    is_newer_version,
    launch_installer,
    parse_github_release,
    parse_version,
)


def _start_range_server(
    payload: bytes,
    *,
    support_range: bool = True,
    release_json: dict | None = None,
    checksum_text: str | None = None,
):
    stats = {"range_requests": [], "full_requests": 0}
    lock = threading.Lock()
    range_re = re.compile(r"bytes=(\d+)-(\d*)")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/release.json" and release_json is not None:
                body = json.dumps(release_json).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/setup.exe.sha256" and checksum_text is not None:
                body = checksum_text.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path != "/setup.exe":
                self.send_response(404)
                self.end_headers()
                return

            rng = self.headers.get("Range")
            if support_range and rng:
                m = range_re.match(rng)
                if m:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else (len(payload) - 1)
                    end = min(end, len(payload) - 1)
                    chunk = payload[start:end + 1]
                    with lock:
                        stats["range_requests"].append((start, end))
                    self.send_response(206)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return

            with lock:
                stats["full_requests"] += 1
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}", stats


def test_version_parsing_and_comparison() -> None:
    assert parse_version("v0.7.8") == (0, 7, 8)
    assert parse_version("Syriatool 1.2.3") == (1, 2, 3)
    assert is_newer_version("v0.7.8", "0.7.7") is True
    assert is_newer_version("0.7.7", "0.7.7") is False
    assert is_newer_version("0.7.6", "0.7.7") is False


def test_https_enforced_by_default(tmp_path: Path) -> None:
    with pytest.raises(AppUpdateError, match="HTTPS"):
        download_fast("http://example.com/Syriatool-Setup-0.8.0.exe", str(tmp_path / "s.exe"))
    with pytest.raises(AppUpdateError, match="HTTPS"):
        download_fast("file:///etc/passwd", str(tmp_path / "s.exe"))


def test_parallel_8_connections_download_and_sha256_verify(tmp_path: Path) -> None:
    payload = os.urandom(700 * 1024)
    expected = hashlib.sha256(payload).hexdigest()
    server, base, stats = _start_range_server(payload, support_range=True)
    try:
        dest = tmp_path / "Syriatool-Setup-0.8.0.exe"
        ticks = []
        path, sha, total, resumed, used, speed = download_fast(
            f"{base}/setup.exe",
            str(dest),
            expected_sha256=expected,
            require_sha256=True,
            connections=8,
            on_progress=lambda d, t, sp: ticks.append((d, t, sp)),
            allow_local_http=True,
        )
        assert path == str(dest)
        assert sha == expected
        assert total == len(payload)
        assert resumed == 0
        assert used == 8
        assert speed >= 0
        assert dest.read_bytes() == payload
        assert len(stats["range_requests"]) >= 9
        assert ticks and ticks[-1][0] == len(payload)
        assert not list(tmp_path.glob("*.part.*"))
        assert not list(tmp_path.glob("*.resume.json"))
    finally:
        server.shutdown()


def test_resumes_from_partial_segments_and_skips_already_downloaded_bytes(tmp_path: Path) -> None:
    payload = os.urandom(600 * 1024)
    expected = hashlib.sha256(payload).hexdigest()
    server, base, stats = _start_range_server(payload, support_range=True)
    try:
        dest = tmp_path / "Syriatool-Setup-0.8.0.exe"
        url = f"{base}/setup.exe"
        seg_size = len(payload) // 4
        ranges = [
            [0, seg_size - 1],
            [seg_size, 2 * seg_size - 1],
            [2 * seg_size, 3 * seg_size - 1],
            [3 * seg_size, len(payload) - 1],
        ]
        (tmp_path / f"{dest.name}.resume.json").write_text(
            json.dumps({"url": url, "total_size": len(payload), "sha256": expected, "ranges": ranges}),
            encoding="utf-8",
        )
        (tmp_path / f"{dest.name}.part.0").write_bytes(payload[ranges[0][0]:ranges[0][1] + 1])
        (tmp_path / f"{dest.name}.part.1").write_bytes(payload[ranges[1][0]:ranges[1][1] + 1])
        half_2 = (ranges[2][1] - ranges[2][0] + 1) // 2
        (tmp_path / f"{dest.name}.part.2").write_bytes(payload[ranges[2][0]:ranges[2][0] + half_2])
        pre_bytes = (ranges[0][1] + 1) + (ranges[1][1] - ranges[1][0] + 1) + half_2

        _p, sha, total, resumed, used, _sp = download_fast(
            url, str(dest), expected_sha256=expected, connections=4, allow_local_http=True,
        )
        assert sha == expected and total == len(payload) and used == 4
        assert resumed == pre_bytes
        assert dest.read_bytes() == payload
        fetched = [r for r in stats["range_requests"] if r != (0, 0)]
        assert len(fetched) == 2
        assert (ranges[2][0] + half_2, ranges[2][1]) in fetched
        assert (ranges[3][0], ranges[3][1]) in fetched
    finally:
        server.shutdown()


def test_cancel_preserves_partial_files_and_rejects_bad_sha256(tmp_path: Path) -> None:
    payload = os.urandom(512 * 1024)
    server, base, _stats = _start_range_server(payload, support_range=True)
    try:
        dest = tmp_path / "cancel.exe"
        ev = threading.Event()
        ev.set()
        with pytest.raises(UpdateCancelled):
            download_fast(f"{base}/setup.exe", str(dest), cancel_event=ev, allow_local_http=True)
        assert not dest.exists()
        assert (tmp_path / f"{dest.name}.resume.json").exists()

        bad_dest = tmp_path / "tampered.exe"
        with pytest.raises(AppUpdateError, match="SHA-256"):
            download_fast(
                f"{base}/setup.exe", str(bad_dest),
                expected_sha256="0" * 64, connections=4, allow_local_http=True,
            )
        assert not bad_dest.exists()
        assert not (tmp_path / f"{bad_dest.name}.tmp").exists()
    finally:
        server.shutdown()


def test_single_stream_fallback_when_server_disables_range(tmp_path: Path) -> None:
    payload = os.urandom(400 * 1024)
    expected = hashlib.sha256(payload).hexdigest()
    server, base, stats = _start_range_server(payload, support_range=False)
    try:
        dest = tmp_path / "single.exe"
        _p, sha, total, _res, used, _sp = download_fast(
            f"{base}/setup.exe", str(dest), expected_sha256=expected,
            connections=8, allow_local_http=True,
        )
        assert used == 1 and sha == expected and total == len(payload)
        assert dest.read_bytes() == payload
        assert stats["full_requests"] >= 1
    finally:
        server.shutdown()


def test_end_to_end_check_and_download_from_release_api(tmp_path: Path) -> None:
    payload = os.urandom(512 * 1024)
    expected = hashlib.sha256(payload).hexdigest()
    release_holder: dict = {}
    server, base, _stats = _start_range_server(
        payload, support_range=True, release_json=release_holder,
        checksum_text=f"{expected}  Syriatool-Setup-0.8.0.exe\n",
    )
    release_holder.update({
        "tag_name": "v0.8.0",
        "html_url": f"{base}/releases/v0.8.0",
        "assets": [
            {
                "name": "Syriatool-Setup-0.8.0.exe",
                "browser_download_url": f"{base}/setup.exe",
                "size": len(payload),
            },
            {
                "name": "Syriatool-Setup-0.8.0.exe.sha256",
                "browser_download_url": f"{base}/setup.exe.sha256",
                "size": 90,
            },
        ],
    })
    try:
        up = check_and_download_update(
            "0.8.0", str(tmp_path), api_url=f"{base}/release.json", allow_local_http=True,
        )
        assert up.status == "up_to_date"

        dl = check_and_download_update(
            "0.7.7", str(tmp_path), api_url=f"{base}/release.json",
            connections=6, allow_local_http=True,
        )
        assert dl.status == "downloaded"
        assert dl.latest_version == "0.8.0"
        assert dl.sha256 == expected
        assert dl.connections_used == 6
        assert Path(dl.installer_path).read_bytes() == payload
    finally:
        server.shutdown()


def test_parse_github_release_supports_native_digest_and_launch_installer(tmp_path: Path) -> None:
    digest = "a" * 64
    rel = parse_github_release({
        "tag_name": "v0.9.0",
        "assets": [{
            "name": "Syriatool-Setup-0.9.0.exe",
            "browser_download_url": "https://github.com/example/Syriatool-Setup-0.9.0.exe",
            "size": 12345,
            "digest": f"sha256:{digest}",
        }],
    })
    assert rel.version == "0.9.0" and rel.sha256 == digest

    fake_exe = tmp_path / "Syriatool-Setup-0.9.0.exe"
    fake_exe.write_bytes(b"MZ")
    launched = []
    launch_installer(str(fake_exe), popen=lambda argv, **kw: launched.append(argv))
    assert launched == [[str(fake_exe), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]]


def test_workspace_has_update_button_when_qt_available() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.ui.workspace import WorkspaceWindow

    _app = QApplication.instance() or QApplication([])
    w = WorkspaceWindow()
    asked = []
    w.update_requested.connect(lambda: asked.append(True))
    w._update_button.click()
    assert asked == [True]
