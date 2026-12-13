#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Reuse immutable artifact guards, then render the actual desktop app twice."""

import errno
import hashlib
import http.cookiejar
import importlib.util
import json
import os
import plistlib
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "exact_candidate", HERE / "verify-desktop-candidate-runtime.py"
)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
backend_smoke = base.smoke


def desktop_executable(backend):
    # macOS Contents also contains Resources/app.asar. Identify the enclosing
    # bundle before applying the Windows resources/app.asar convention.
    parents = list(backend.parents)
    for parent in parents:
        if parent.suffix == ".app":
            info = plistlib.loads((parent / "Contents/Info.plist").read_bytes())
            name = info["CFBundleExecutable"]
            if (
                not isinstance(name, str)
                or Path(name).name != name
                or name in {".", ".."}
            ):
                raise ValueError("Unsafe packaged Mac executable name")
            executable = parent / "Contents/MacOS" / name
            if not executable.is_file():
                raise ValueError("Packaged Mac desktop executable missing")
            return executable
    for parent in parents:
        if (parent / "resources/app.asar").is_file():
            candidates = [
                p
                for p in parent.glob("*.exe")
                if p.name.lower() not in {"crashpad_handler.exe", "elevate.exe"}
            ]
            if len(candidates) != 1:
                raise ValueError("Ambiguous packaged Windows desktop executable")
            return candidates[0]
    raise ValueError("The original package has no desktop shell")


def unused_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def desktop_port():
    # The shipped shell intentionally trusts only its standard loopback port.
    # Refuse a competing listener instead of inspecting or stopping that app.
    with socket.socket() as probe:
        # Windows may defer a refused loopback connection for over one second.
        # A timeout remains an error; never mistake a pending connection for free.
        probe.settimeout(5)
        result = probe.connect_ex(("127.0.0.1", 9338))
    if result == 0:
        raise OSError(errno.EADDRINUSE, "A live app already owns the desktop port")
    if result not in {errno.ECONNREFUSED, getattr(errno, "WSAECONNREFUSED", 10061)}:
        raise OSError(result, "The private desktop port could not be checked")
    # A closed listener's TIME_WAIT sockets must not be mistaken for a live app.
    return 9338


def preload_source_digest(path):
    # Match the generated LF file in the frozen package, while permitting Git's
    # Windows checkout conversion. Never normalize observed runtime source.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def profile_certificate(profile):
    # The listener can start before an identity context exists. In that case
    # storage_path points at the profile's storage directory instead.
    candidates = [
        path
        for pattern in ("storage/ssl/cert.pem", "storage/identities/*/ssl/cert.pem")
        for path in profile.glob(pattern)
        if path.is_file()
    ]
    if not candidates:
        return None
    if len(candidates) != 1:
        raise ValueError("Ambiguous test profile TLS certificates")
    cert = candidates[0]
    if not cert.resolve(strict=True).is_relative_to(profile.resolve(strict=True)):
        raise ValueError("TLS certificate outside the isolated profile")
    return cert


def graphical_smoke(backend, output, version):
    backend_result = backend_smoke(backend, output, version)
    executable = desktop_executable(backend)
    profile = output / "isolated-profile"
    identity = profile / "storage/identity"
    original_identity = hashlib.file_digest(identity.open("rb"), "sha256").hexdigest()
    rounds = []
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("MESHCHAT_")
    }
    environment.update(
        MESHCHAT_STORAGE_DIR=str(profile / "storage"),
        MESHCHAT_RETICULUM_CONFIG_DIR=str(profile / ".reticulum"),
        XDG_CONFIG_HOME=str(output / "isolated-desktop-config"),
    )
    for attempt in range(2):
        port, debug_port = desktop_port(), unused_port()
        while port == debug_port:
            debug_port = unused_port()
        origin = f"https://127.0.0.1:{port}"
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                raise ValueError("The isolated app must not redirect requests")

        client = urllib.request.build_opener(
            NoRedirect(),
            urllib.request.HTTPSHandler(context=tls),
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )

        def get(path, *, _client=client, _origin=origin):
            with _client.open(_origin + path, timeout=4) as response:
                return json.loads(response.read(4 * 1024 * 1024))

        command = [
            str(executable),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--data-dir",
            str(profile),
            "--user-data-dir=" + str(output / "isolated-electron-data"),
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=" + str(debug_port),
        ]
        if any(
            "--no-sandbox" in arg or "--disable-gpu-sandbox" in arg for arg in command
        ):
            raise ValueError("Sandbox-disabling flags are forbidden")
        with (output / f"desktop-start-{attempt}.log").open("wb") as log:
            process = subprocess.Popen(
                command,
                cwd=executable.parent,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )
            try:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            "The packaged desktop shell exited before readiness"
                        )
                    try:
                        # Trust only the leaf generated inside this isolated test profile.
                        cert = profile_certificate(profile)
                        if cert is None:
                            time.sleep(0.5)
                            continue
                        tls.load_verify_locations(cafile=str(cert))
                        status = get("/api/v1/status")
                        if status.get("ui_ready") and status.get("network_ready"):
                            break
                    except (
                        urllib.error.URLError,
                        ssl.SSLError,
                        TimeoutError,
                        json.JSONDecodeError,
                    ):
                        pass
                    time.sleep(0.5)
                else:
                    raise TimeoutError("The actual desktop app did not become ready")
                if status["version"] != version or not status.get("is_loopback_bind"):
                    raise ValueError("Wrong desktop runtime or listening address")
                if get("/api/v1/reticulum/interfaces")["interfaces"]:
                    raise ValueError(
                        "The graphical fixture configured a public mesh interface"
                    )
                screenshot = output / f"actual-desktop-window-{attempt}.png"
                report = output / f"actual-desktop-window-{attempt}.json"
                subprocess.run(
                    [
                        base.program("node"),
                        str(HERE / "capture-desktop-window.mjs"),
                        str(debug_port),
                        origin,
                        str(screenshot),
                        str(report),
                        str(HERE.parents[1] / "electron/preload.bundle.js"),
                    ],
                    check=True,
                    timeout=110,
                )
                observed = json.loads(report.read_text())
                if (
                    not observed["ok"]
                    or not observed["actual_live_page"]
                    or observed["sandbox_disabled"]
                    or not observed["sandboxed_preload_verified"]
                ):
                    raise ValueError("Live desktop observation failed")
                security = observed["renderer_security_observation"]
                expected_preload = HERE.parents[1] / "electron/preload.bundle.js"
                if security.get("original_preload_sha256") != preload_source_digest(
                    expected_preload
                ):
                    raise ValueError(
                        "The security observation used a different preload source"
                    )
                if (
                    security.get("type") != "renderer"
                    or security.get("sandboxed") is not True
                    or security.get("contextIsolated") is not True
                ):
                    raise ValueError(
                        "Original renderer security fields do not confirm sandboxing"
                    )
                config = get("/api/v1/config")["config"]
                if (
                    config["display_name"] != "Offline candidate profile"
                    or config["auto_announce_enabled"]
                ):
                    raise ValueError(
                        "The graphical restart changed saved test settings"
                    )
                if (
                    hashlib.file_digest(identity.open("rb"), "sha256").hexdigest()
                    != original_identity
                ):
                    raise ValueError(
                        "The graphical restart changed the Reticulum identity"
                    )
                rounds.append(
                    {
                        "actual_window_captured": True,
                        "screenshot": screenshot.name,
                        "screenshot_sha256": observed["screenshot_sha256"],
                        "identity_and_settings_preserved": True,
                        "actual_live_page_snapshot": observed["snapshot"],
                        "renderer_security_observation": security,
                        "sandbox_disabled": False,
                        "sandboxed_preload_verified": observed[
                            "sandboxed_preload_verified"
                        ],
                    }
                )
            finally:
                base.stop_owned(process)
                closed = False
                for _ in range(20):
                    try:
                        get("/api/v1/status")
                    except (OSError, ValueError):
                        closed = True
                        break
                    time.sleep(0.5)
                if not closed:
                    raise RuntimeError(
                        "The owned desktop backend did not close before restart"
                    )
    return {
        "passed": True,
        "backend": backend_result,
        "graphical_rounds": rounds,
        "graphical_test": True,
        "acoustic_test": False,
        "synthetic_profile_only": True,
        "desktop_executable_sha256": hashlib.file_digest(
            executable.open("rb"), "sha256"
        ).hexdigest(),
        "public_mesh_interfaces_configured": False,
        "regular_apps_touched": False,
        "actual_screenshot_review_pending": True,
        "harness_source": os.environ.get("GITHUB_SHA"),
        "harness_file_sha256": {
            name: hashlib.file_digest((HERE / name).open("rb"), "sha256").hexdigest()
            for name in [
                "verify-desktop-candidate-gui.py",
                "capture-desktop-window.mjs",
                "verify-desktop-candidate-runtime.py",
            ]
        },
    }


base.smoke = graphical_smoke
if __name__ == "__main__":
    base.main()
