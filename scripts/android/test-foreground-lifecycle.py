#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Exercise actual foreground-service handoff on an explicitly selected emulator.

Requires the app already installed and started. Never clears app data, installs
an APK, grants a battery exemption, connects public peers or uses a handset.
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import re
import socket
import ssl
import subprocess
import time
import urllib.request
from pathlib import Path


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--package", default="com.haadkoe.meshchatnext")
    parser.add_argument("--host-port", type=int, default=18593)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--idle-seconds", type=int, default=20)
    args = parser.parse_args()
    if not re.fullmatch(r"emulator-\d+", args.serial):
        parser.error("Only an explicitly selected emulator is permitted")
    if (
        not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+", args.package)
        or not 1024 <= args.host_port <= 65535
        or not 10 <= args.idle_seconds <= 120
    ):
        parser.error("Invalid isolated-emulator arguments")
    report = {
        "ok": False,
        "serial": args.serial,
        "physical_devices_touched": False,
        "app_data_cleared": False,
        "battery_policy_changed": False,
        "rounds": [],
    }
    forward = False
    original_finish = None

    def adb(*command):
        return subprocess.check_output(
            [args.adb, "-s", args.serial, *command],
            stderr=subprocess.STDOUT,
            timeout=40,
        )

    def pid():
        return adb("shell", "pidof", args.package).decode().strip()

    def foreground():
        text = adb("shell", "dumpsys", "activity", "services", args.package).decode()
        for block in re.split(r"(?=\* ServiceRecord\{)", text):
            first = block.strip().splitlines()[0] if block.strip() else ""
            if "MeshChatForegroundService" in first and args.package in first:
                if re.search(r"\bisForeground=true\b", block):
                    return True
        return False

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_args, **_kwargs):
            raise RuntimeError("Private app requests must not redirect")

    def wait(function, seconds=90):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                value = function()
                if value:
                    return value
            except (OSError, ValueError, subprocess.CalledProcessError):
                pass
            time.sleep(1)
        raise TimeoutError("The emulator did not meet the required lifecycle state")

    def save():
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")

    try:
        require(
            adb("shell", "getprop", "ro.kernel.qemu").strip() == b"1",
            "The required emulator lifecycle condition was not satisfied",
        )
        sdk = int(adb("shell", "getprop", "ro.build.version.sdk").strip())
        require(sdk >= 24, "An Android version supported by neXt is required")
        report["android_sdk"] = sdk
        package_state = adb("shell", "dumpsys", "package", args.package).decode()
        target = re.search(r"\btargetSdk=(\d+)\b", package_state)
        require(target is not None, "Cannot verify the installed app target SDK")
        report["installed_target_sdk"] = int(target[1])
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", args.host_port))
        adb("forward", "--no-rebind", f"tcp:{args.host_port}", "tcp:8012")
        forward = True
        certificate = wait(
            lambda: ssl.get_server_certificate(("127.0.0.1", args.host_port), timeout=3)
        )
        context = ssl.create_default_context(cadata=certificate)
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )
        origin = f"https://127.0.0.1:{args.host_port}"

        def api(path):
            with opener.open(origin + "/api/v1/" + path, timeout=10) as response:
                require(
                    response.status == 200,
                    "The required emulator lifecycle condition was not satisfied",
                )
                return json.load(response)

        api("auth/csrf")
        wait(lambda: api("status").get("network_ready"))
        original_identity = api("config")["config"]["identity_hash"]
        original_pid = pid()
        require(
            re.fullmatch("\\d+", original_pid),
            "The required emulator lifecycle condition was not satisfied",
        )
        # Unlike the retiring implementation, protection is already present
        # before Home/screen-off can remove the activity's start exemption.
        wait(foreground, 20)
        report["foreground_service_established_before_leaving_UI"] = True
        original_finish = (
            adb("shell", "settings", "get", "global", "always_finish_activities")
            .decode()
            .strip()
        )
        for destroy_activity in (False, True):
            if destroy_activity:
                adb(
                    "shell",
                    "settings",
                    "put",
                    "global",
                    "always_finish_activities",
                    "1",
                )
            adb("shell", "input", "keyevent", "KEYCODE_HOME")
            adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
            # No UI launch or backend request during this screen-off interval.
            time.sleep(args.idle_seconds)
            require(
                pid() == original_pid, "The app process died during background handoff"
            )
            require(
                foreground(),
                "The connection foreground service stopped with its activity",
            )
            require(
                api("status").get("network_ready"),
                "The live background backend is unavailable",
            )
            require(
                api("config")["config"]["identity_hash"] == original_identity,
                "The required emulator lifecycle condition was not satisfied",
            )
            logs = adb("logcat", "-d", "--pid=" + original_pid, "-v", "brief").decode(
                errors="replace"
            )
            require(
                "FATAL EXCEPTION" not in logs
                and "ForegroundServiceStartNotAllowedException" not in logs,
                "The required emulator lifecycle condition was not satisfied",
            )
            report["rounds"].append(
                {
                    "activity_destruction_enabled": destroy_activity,
                    "screen_off_seconds": args.idle_seconds,
                    "same_process_alive": True,
                    "service_still_foreground": True,
                    "background_backend_healthy": True,
                    "identity_preserved": True,
                }
            )
            save()
            adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
            adb("shell", "wm", "dismiss-keyguard")
            adb(
                "shell",
                "am",
                "start",
                "-W",
                "-n",
                args.package + "/com.meshchatnext.MainActivity",
            )
            wait(lambda: api("status").get("network_ready"))
            require(
                pid() == original_pid
                and api("config")["config"]["identity_hash"] == original_identity,
                "The required emulator lifecycle condition was not satisfied",
            )
        report.update(
            ok=True,
            identity_preserved=True,
            activity_recreation_preserved_service=True,
            exact_identity_fingerprint=hashlib.sha256(
                original_identity.encode()
            ).hexdigest(),
        )
    except BaseException as error:
        report["error"] = type(error).__name__ + ": " + str(error)[:350]
        try:
            args.report.with_suffix(".logcat.txt").write_bytes(adb("logcat", "-d"))
        except Exception:
            pass
        raise
    finally:
        try:
            if original_finish is not None:
                if original_finish == "null":
                    adb(
                        "shell",
                        "settings",
                        "delete",
                        "global",
                        "always_finish_activities",
                    )
                else:
                    adb(
                        "shell",
                        "settings",
                        "put",
                        "global",
                        "always_finish_activities",
                        original_finish,
                    )
                report["original_activity_policy_restored"] = True
        finally:
            if forward:
                adb("forward", "--remove", f"tcp:{args.host_port}")
            save()
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
