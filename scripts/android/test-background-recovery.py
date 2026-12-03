#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Verify real Android sticky-service recovery on a disposable, rooted emulator.

Run after the ordinary startup smoke test. Never targets a physical handset.
Kills only the selected package's main process, without force-stop or UI launch,
and requires its foreground service and healthy backend to return together.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import subprocess
import time
import urllib.request
from contextlib import ExitStack, contextmanager
from pathlib import Path


def battery_exempt(adb, package):
    """Read the selected package's actual system/user battery allowlist entry."""
    rows = adb("shell", "dumpsys", "deviceidle", "whitelist").decode().splitlines()
    return any(
        len(parts := row.split(",")) == 3 and parts[1] == package for row in rows
    )


@contextmanager
def background_battery_access(adb, package, report, grant=False):
    """Model the existing checkup permission only on the guarded test emulator."""
    before = battery_exempt(adb, package)
    report["background_battery_access_before"] = before
    report["background_battery_access_granted_for_test"] = False
    changed = grant and not before
    try:
        if changed:
            adb("shell", "dumpsys", "deviceidle", "whitelist", "+" + package)
            if not battery_exempt(adb, package):
                raise RuntimeError("The test background battery access was not granted")
            report["background_battery_access_granted_for_test"] = True
        yield
    finally:
        if changed:
            try:
                adb("shell", "dumpsys", "deviceidle", "whitelist", "-" + package)
                if battery_exempt(adb, package):
                    raise RuntimeError(
                        "The original background battery policy was not restored"
                    )
                report["original_background_battery_policy_restored"] = True
            except Exception as error:
                report["ok"] = False
                report["battery_policy_cleanup_error"] = type(error).__name__
                raise
        else:
            report["original_background_battery_policy_restored"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--package", default="com.haadkoe.meshchatnext")
    parser.add_argument("--host-port", type=int, default=18584)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--expect-unavailable",
        action="store_true",
        help="Record the pre-fix negative control",
    )
    parser.add_argument(
        "--grant-background-battery-access",
        action="store_true",
        help="Model acceptance of Permission checkup's existing Background battery access on this disposable emulator, then restore its original policy",
    )
    args = parser.parse_args()
    if not re.fullmatch(r"emulator-[0-9]+", args.serial):
        parser.error("Only an explicitly selected emulator is permitted")
    if not re.fullmatch(
        r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", args.package
    ):
        parser.error("Invalid Android package")
    if not 1024 <= args.host_port <= 65535 or not 10 <= args.timeout <= 300:
        parser.error("Use a valid unprivileged host port and 10-300 second timeout")

    report = {
        "ok": False,
        "device": args.serial,
        "physical_device_allowed": False,
        "expected_backend_recovery": not args.expect_unavailable,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)

    def save():
        args.report.write_text(json.dumps(report, indent=2) + "\n")

    def adb(*command, check=True):
        result = subprocess.run(
            [args.adb, "-s", args.serial, *command],
            capture_output=True,
            timeout=35,
            check=False,
        )
        if check and result.returncode:
            raise RuntimeError(
                "adb "
                + command[0]
                + " failed: "
                + result.stderr.decode(errors="replace")[:300]
            )
        return result.stdout

    opener = None
    battery_scope = ExitStack()

    def status():
        try:
            with opener.open(
                f"https://127.0.0.1:{args.host_port}/api/v1/status", timeout=2
            ) as response:
                state = json.load(response)
                return (
                    state.get("status") == "ok" and state.get("network_ready") is True
                )
        except (OSError, ValueError):
            return False

    try:
        if adb("shell", "getprop", "ro.kernel.qemu").strip() != b"1":
            raise RuntimeError(
                "Refusing to restart a process outside an Android emulator"
            )
        adb("root")
        adb("wait-for-device")
        if adb("shell", "id", "-u").strip() != b"0":
            raise RuntimeError(
                "Use a disposable userdebug emulator with adb root support"
            )
        battery_scope.enter_context(
            background_battery_access(
                adb, args.package, report, args.grant_background_battery_access
            )
        )
        adb("forward", f"tcp:{args.host_port}", "tcp:8012")
        identity_path = None
        for base in [
            f"/sdcard/Android/data/{args.package}/files",
            f"/data/user/0/{args.package}/files",
        ]:
            path = base + "/meshchatnext/storage/identity"
            identity = adb("exec-out", "cat", path, check=False)
            if len(identity) == 64:
                identity_path = path
                break
        if identity_path is None:
            raise RuntimeError("The test app has no established identity to preserve")
        # Trust only this app's generated public certificate, obtained over the
        # selected emulator's ADB transport. Keep TLS hostname checks enabled;
        # the certificate includes 127.0.0.1. Never use proxy environment state.
        certificate = adb(
            "exec-out", "cat", str(Path(identity_path).parent / "ssl/cert.pem")
        )
        context = ssl.create_default_context(cadata=certificate.decode("ascii"))
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=context),
        )
        ready_deadline = time.monotonic() + args.timeout
        while not status():
            if time.monotonic() >= ready_deadline:
                raise RuntimeError("The normal startup backend did not become ready")
            time.sleep(2)
        report["identity_before_sha256"] = hashlib.sha256(identity).hexdigest()
        adb("shell", "input", "keyevent", "KEYCODE_HOME")
        service_name = "com.meshchatnext.MeshChatForegroundService"
        # onStop follows the asynchronous Home transition, after the backend
        # can already be healthy. Wait for the real service, not a fixed delay.
        service_began = time.monotonic()
        service_deadline = service_began + min(args.timeout, 30)
        while True:
            before = adb(
                "shell", "dumpsys", "activity", "services", args.package
            ).decode()
            if service_name in before and "isForeground=true" in before:
                break
            if time.monotonic() >= service_deadline:
                raise RuntimeError("The foreground connection service did not start")
            time.sleep(1)
        report["service_startup_wait_seconds"] = round(
            time.monotonic() - service_began, 1
        )
        old_pid = adb("shell", "pidof", args.package).strip().decode()
        if not old_pid.isdigit():
            raise RuntimeError("Expected exactly one main app process")
        report["old_pid"] = int(old_pid)
        save()
        adb("shell", "kill", "-9", old_pid)
        began = time.monotonic()
        rows = []
        new_pid = ""
        while time.monotonic() - began < args.timeout:
            new_pid = adb("shell", "pidof", args.package, check=False).strip().decode()
            healthy = status()
            rows.append(
                {
                    "elapsed_seconds": round(time.monotonic() - began, 1),
                    "pid": new_pid,
                    "healthy": healthy,
                }
            )
            if healthy:
                break
            time.sleep(3)
        after = adb("shell", "dumpsys", "activity", "services", args.package).decode()
        activities = adb("shell", "dumpsys", "activity", "activities").decode()
        resumed = [
            row
            for row in activities.splitlines()
            if "mResumedActivity:" in row or "topResumedActivity=" in row
        ]
        if any(args.package in row for row in resumed):
            raise RuntimeError(
                "Activity reopened; this does not prove background-only recovery"
            )
        report.update(
            observations=rows,
            backend_recovered=healthy,
            activity_reopened=False,
            new_pid=int(new_pid) if new_pid.isdigit() else None,
            service_recreated=bool(
                new_pid
                and new_pid != old_pid
                and service_name in after
                and "isForeground=true" in after
            ),
            identity_after_sha256=hashlib.sha256(
                adb("exec-out", "cat", identity_path)
            ).hexdigest(),
        )
        if not report["service_recreated"]:
            raise RuntimeError("Android did not recreate the sticky foreground service")
        if report["identity_after_sha256"] != report["identity_before_sha256"]:
            raise RuntimeError("The saved Reticulum identity changed")
        if healthy == args.expect_unavailable:
            raise RuntimeError("Backend recovery did not match the expected result")
        report["ok"] = True
        save()
    except BaseException as error:
        report["error"] = type(error).__name__ + ": " + str(error)[:400]
        save()
        # This program rejects physical devices before any ADB command. Retain
        # the disposable emulator's actual lifecycle evidence on failure instead
        # of replacing a missing service with an unexplained timeout or retry.
        diagnostics = {}
        commands = {
            "services": ("shell", "dumpsys", "activity", "services", args.package),
            "activities": ("shell", "dumpsys", "activity", "activities"),
            "window": ("shell", "dumpsys", "window"),
            "logcat": ("logcat", "-d", "-t", "10000", "-v", "time"),
        }
        for name, command in commands.items():
            try:
                data = adb(*command, check=False)
                target = args.report.parent / (name + ".txt")
                target.write_bytes(data)
                diagnostics[name] = {"saved": True, "bytes": len(data)}
            except Exception as diagnostic_error:
                diagnostics[name] = {"error": type(diagnostic_error).__name__}
        report["failure_diagnostics"] = diagnostics
        save()
        raise
    finally:
        try:
            battery_scope.close()
        finally:
            adb("forward", "--remove", f"tcp:{args.host_port}", check=False)
            save()
    print(
        json.dumps(
            {key: value for key, value in report.items() if key != "observations"}
        )
    )


if __name__ == "__main__":
    main()
