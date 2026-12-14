# SPDX-License-Identifier: 0BSD

"""Resilience checks for android/app/src/main/python/meshchat_wrapper.py."""

from __future__ import annotations

import hashlib
import hmac
import http.server
import importlib
import json
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_ANDROID_PY = _REPO_ROOT / "android" / "app" / "src" / "main" / "python"
_ANDROID_API_TOKEN = "a" * 43
if str(_ANDROID_PY) not in sys.path:
    sys.path.insert(0, str(_ANDROID_PY))


def _start_server(meshchat_wrapper, *args, **kwargs):
    kwargs["api_token"] = _ANDROID_API_TOKEN
    return meshchat_wrapper.start_server(*args, **kwargs)


def _free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_start_server_fails_closed_without_android_capability():
    import meshchat_wrapper
    import pytest

    importlib.reload(meshchat_wrapper)
    with pytest.raises(RuntimeError, match="authorization is unavailable"):
        meshchat_wrapper.start_server(8000, None)


def test_android_startup_preserves_urlsafe_token_prefixes(monkeypatch):
    import argparse

    import meshchat_wrapper
    import pytest

    # Exercise the real backend parser, stopping before any listener starts.
    class Parsed(BaseException):
        pass

    parse = argparse.ArgumentParser.parse_args

    def capture(parser, *args, **kwargs):
        parsed = parse(parser, *args, **kwargs)
        raise Parsed(parsed)

    importlib.reload(meshchat_wrapper)
    monkeypatch.setattr(sys, "argv", sys.argv.copy())
    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    monkeypatch.setattr(
        meshchat_wrapper, "_wait_for_own_backend_or_free_port", lambda *a, **kw: "free"
    )
    for prefix in ("a", "_", "-", "--"):
        value = prefix + "a" * (43 - len(prefix))
        with pytest.raises(Parsed) as caught:
            meshchat_wrapper.start_server(8000, None, api_token=value)
        parsed = caught.value.args[0]
        assert parsed.android_api_token == value
        assert parsed.headless and parsed.host == "127.0.0.1"


class _FakeStatusHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/.well-known/meshchat-android-auth?"):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            nonce = query.get("nonce", [""])[0]
            token = getattr(self.server, "api_token", None)
            if not token or len(nonce) != 43:
                self.send_response(400)
                self.end_headers()
                return
            proof = hmac.new(
                token.encode("ascii"),
                nonce.encode("ascii"),
                hashlib.sha256,
            ).hexdigest()
            body = json.dumps({"proof": proof}).encode("utf-8")
            self.server.last_auth_path = self.path
            self.server.last_auth_header = self.headers.get(
                "X-Meshchat-Android-Token",
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/api/v1/status":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(
            {
                "status": "ok",
                "stage": "ready",
                "network_ready": True,
                "network_degraded": False,
                "listen_port": self.server.server_port,
                "https_enabled": True,
            },
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args, **_kwargs):
        pass


def test_start_server_second_call_skips_while_main_blocks(monkeypatch):
    import meshchatnext.meshchat as mm

    entered = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def fake_main():
        calls.append(1)
        entered.set()
        assert release.wait(timeout=10.0)

    monkeypatch.setattr(mm, "main", fake_main)
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)

    th = threading.Thread(
        target=lambda: _start_server(meshchat_wrapper, 8000, None),
        daemon=True,
    )
    th.start()
    assert entered.wait(timeout=10.0)
    assert calls == [1]

    _start_server(meshchat_wrapper, 8000, None)
    assert calls == [1]

    release.set()
    th.join(timeout=10.0)


def test_start_server_hook_failure_still_invokes_main(monkeypatch):
    import meshchatnext.meshchat as mm

    calls: list[int] = []

    monkeypatch.setattr(mm, "main", lambda: calls.append(1))

    def boom(*_a, **_k):
        raise RuntimeError("hook test")

    monkeypatch.setattr("meshchatnext.android_push_bridge.install_websocket_hook", boom)
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    _start_server(meshchat_wrapper, 8000, None)
    assert calls == [1]


def test_start_server_clears_stale_storage_lock(monkeypatch, tmp_path):
    import meshchatnext.meshchat as mm

    calls: list[int] = []
    monkeypatch.setattr(mm, "main", lambda: calls.append(1))

    storage = tmp_path / "meshchatnext" / "storage"
    storage.mkdir(parents=True)
    lock_path = storage / ".meshchatnext.lock"
    lock_path.write_bytes(b"12345")

    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    _start_server(meshchat_wrapper, 8000, str(tmp_path))
    assert calls == [1]
    assert not lock_path.exists()


def test_clear_stale_storage_lock_missing_is_ok(tmp_path):
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    meshchat_wrapper._clear_stale_storage_lock(str(tmp_path / "missing"))
    storage = tmp_path / "storage"
    storage.mkdir()
    meshchat_wrapper._clear_stale_storage_lock(str(storage))


def test_start_server_systemexit_includes_cause(monkeypatch):
    import pytest

    import meshchatnext.meshchat as mm

    def fake_main():
        try:
            raise RuntimeError("storage lock held by pid 12345")
        except RuntimeError as exc:
            raise SystemExit(1) from exc

    monkeypatch.setattr(mm, "main", fake_main)
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    with pytest.raises(RuntimeError) as excinfo:
        _start_server(meshchat_wrapper, 8000, None)
    message = str(excinfo.value)
    assert "code=1" in message
    assert "storage lock held by pid 12345" in message


def test_wait_for_own_backend_or_free_port_reports_free_port():
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    port = _free_port()
    outcome = meshchat_wrapper._wait_for_own_backend_or_free_port(
        port,
        wait_seconds=1.0,
        poll_interval=0.1,
    )
    assert outcome == "free"


def test_wait_for_own_backend_or_free_port_detects_existing_backend():
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    port = _free_port()
    server = http.server.HTTPServer(("127.0.0.1", port), _FakeStatusHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        started = time.monotonic()
        outcome = meshchat_wrapper._wait_for_own_backend_or_free_port(
            port,
            wait_seconds=5.0,
            poll_interval=0.1,
            probe_timeout=1.0,
        )
        elapsed = time.monotonic() - started
        assert outcome == "serving"
        assert elapsed < 4.0
    finally:
        server.shutdown()
        thread.join(timeout=5.0)


def test_android_backend_probe_proves_ownership_without_sending_token():
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    port = _free_port()
    server = http.server.HTTPServer(("127.0.0.1", port), _FakeStatusHandler)
    server.api_token = _ANDROID_API_TOKEN
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        outcome = meshchat_wrapper._wait_for_own_backend_or_free_port(
            port,
            api_token=_ANDROID_API_TOKEN,
            wait_seconds=1.0,
            poll_interval=0.1,
            probe_timeout=0.3,
        )
        assert outcome == "serving"
        assert _ANDROID_API_TOKEN not in server.last_auth_path
        assert server.last_auth_header is None

        outcome = meshchat_wrapper._wait_for_own_backend_or_free_port(
            port,
            api_token="b" * 43,
            wait_seconds=0.2,
            poll_interval=0.1,
            probe_timeout=0.3,
        )
        assert outcome == "busy"
    finally:
        server.shutdown()
        thread.join(timeout=5.0)


def test_wait_for_own_backend_or_free_port_reports_busy_for_foreign_listener():
    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    port = _free_port()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", port))
    listener.listen(1)
    try:
        outcome = meshchat_wrapper._wait_for_own_backend_or_free_port(
            port,
            wait_seconds=0.2,
            poll_interval=0.1,
            probe_timeout=0.3,
        )
        assert outcome == "busy"
    finally:
        listener.close()


def test_start_server_skips_duplicate_when_backend_already_serving(monkeypatch):
    import meshchatnext.meshchat as mm

    calls: list[int] = []
    monkeypatch.setattr(mm, "main", lambda: calls.append(1))

    import meshchat_wrapper

    importlib.reload(meshchat_wrapper)
    monkeypatch.setattr(
        meshchat_wrapper,
        "_wait_for_own_backend_or_free_port",
        lambda *_a, **_k: "serving",
    )

    _start_server(meshchat_wrapper, 8000, None)
    assert calls == []
    assert meshchat_wrapper._server_loop_active is False


def test_background_service_does_not_rebind_active_activity_bridges(monkeypatch):
    import meshchat_wrapper

    import meshchatnext.meshchat as mm

    importlib.reload(meshchat_wrapper)
    entered, release = threading.Event(), threading.Event()
    bindings = []
    calls = []

    def main():
        calls.append(1)
        entered.set()
        assert release.wait(timeout=10)

    monkeypatch.setattr(mm, "main", main)
    monkeypatch.setattr(
        meshchat_wrapper,
        "_install_android_rnode_support",
        lambda context: bindings.append(("radio", context)),
    )
    monkeypatch.setattr(
        meshchat_wrapper,
        "_install_android_locallink_support",
        lambda context: bindings.append(("local", context)),
    )
    worker = threading.Thread(
        target=lambda: _start_server(
            meshchat_wrapper,
            _free_port(),
            None,
            "activity",
        ),
        daemon=True,
    )
    worker.start()
    try:
        assert entered.wait(timeout=10)
        _start_server(
            meshchat_wrapper,
            8000,
            None,
            "service",
            background=True,
        )
        assert calls == [1]
        assert bindings == [("radio", "activity"), ("local", "activity")]
        _start_server(meshchat_wrapper, 8000, None, "replacement_activity")
        assert calls == [1]
        assert bindings[-2:] == [
            ("radio", "replacement_activity"),
            ("local", "replacement_activity"),
        ]
    finally:
        release.set()
        worker.join(timeout=10)
    assert not worker.is_alive()


def test_cold_service_start_accepts_activity_without_duplicate_backend(monkeypatch):
    import meshchat_wrapper

    import meshchatnext.meshchat as mm

    importlib.reload(meshchat_wrapper)
    entered, release = threading.Event(), threading.Event()
    bindings = []
    calls = []

    def main():
        calls.append(1)
        entered.set()
        assert release.wait(timeout=10)

    monkeypatch.setattr(mm, "main", main)
    monkeypatch.setattr(
        meshchat_wrapper,
        "_install_android_rnode_support",
        lambda context: bindings.append(("radio", context)),
    )
    monkeypatch.setattr(
        meshchat_wrapper,
        "_install_android_locallink_support",
        lambda context: bindings.append(("local", context)),
    )
    worker = threading.Thread(
        target=lambda: _start_server(
            meshchat_wrapper,
            _free_port(),
            None,
            "service",
            background=True,
        ),
        daemon=True,
    )
    worker.start()
    try:
        assert entered.wait(timeout=10)
        assert bindings == [("radio", "service"), ("local", "service")]
        _start_server(meshchat_wrapper, 8000, None, "activity")
        assert calls == [1]
        assert bindings[-2:] == [("radio", "activity"), ("local", "activity")]
        _start_server(
            meshchat_wrapper,
            8000,
            None,
            "service",
            background=True,
        )
        assert bindings[-2:] == [("radio", "activity"), ("local", "activity")]
    finally:
        release.set()
        worker.join(timeout=10)
    assert not worker.is_alive()
    assert meshchat_wrapper._server_loop_active is False


def test_android_recovery_saves_bytes_before_adjusting_startup_flags(tmp_path):
    import meshchat_wrapper
    from RNS.vendor.configobj import ConfigObj

    path = tmp_path / "config"
    damaged = b"[reticulum]\nshare_instance = Yes\n[interfaces]\n[[unfinished\n"
    path.write_bytes(damaged)
    meshchat_wrapper._ensure_android_reticulum_config(str(tmp_path))
    backups = list(tmp_path.glob("config.corrupt.*"))
    assert len(backups) == 1 and backups[0].read_bytes() == damaged
    cfg = ConfigObj(str(path))
    assert not cfg["reticulum"].as_bool("share_instance")
    assert not cfg["reticulum"].as_bool("panic_on_interface_error")
    assert not cfg["interfaces"]


def test_android_recovers_undecodable_file_before_reading_as_utf8(tmp_path):
    import meshchat_wrapper

    path = tmp_path / "config"
    damaged = b"\xff\xfe\xff"
    path.write_bytes(damaged)
    meshchat_wrapper._ensure_android_reticulum_config(str(tmp_path))
    assert next(tmp_path.glob("config.corrupt.*")).read_bytes() == damaged
    repaired = path.read_bytes()
    meshchat_wrapper._ensure_android_reticulum_config(str(tmp_path))
    assert path.read_bytes() == repaired
    assert len(list(tmp_path.glob("config.corrupt.*"))) == 1


def test_android_valid_interface_survives_normal_startup(tmp_path):
    import meshchat_wrapper

    path = tmp_path / "config"
    saved = "[interfaces]\n[[Private]]\n  type = TCPClientInterface\n  enabled = No\n"
    path.write_text("[reticulum]\n  share_instance = Yes\n" + saved, encoding="utf-8")
    meshchat_wrapper._ensure_android_reticulum_config(str(tmp_path))
    content = path.read_text(encoding="utf-8")
    assert content.endswith(saved)
    assert "share_instance = No" in content
    assert "panic_on_interface_error = No" in content
    assert not list(tmp_path.glob("config.corrupt.*"))
