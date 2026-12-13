# SPDX-License-Identifier: 0BSD

"""Sanity checks for the Android emulator smoke CI script."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / "scripts" / "ci" / "android-emulator-smoke.sh"


def test_smoke_script_exists_and_is_executable():
    assert _SCRIPT.is_file()
    assert os.access(_SCRIPT, os.X_OK)


def test_smoke_script_bash_syntax():
    subprocess.run(["bash", "-n", str(_SCRIPT)], check=True)  # nosec: BAN-B607


def test_smoke_script_requires_apk_arg():
    proc = subprocess.run(  # nosec: BAN-B607
        ["bash", str(_SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "usage:" in (proc.stderr + proc.stdout)


def test_workflow_references_smoke_script():
    workflow = (
        _REPO / ".github" / "workflows" / "android-emulator-smoke.yml"
    ).read_text(encoding="utf-8")
    assert "scripts/ci/android-startup-navigation-tests.sh" in workflow
    assert "reactivecircus/android-emulator-runner@" in workflow
    assert "MESHCHATNEXT_ABIS" in workflow
    assert "x86_64" in workflow
    # Runner executes each script: line with /usr/bin/sh (dash). A bare
    # set -euo pipefail there fails with "Illegal option -o pipefail".
    parsed = yaml.safe_load(workflow)
    smoke_step = next(
        step
        for step in parsed["jobs"]["smoke"]["steps"]
        if step.get("name") == "Run emulator smoke"
    )
    smoke_script = smoke_step["with"]["script"]
    assert "bash scripts/ci/android-startup-navigation-tests.sh" in smoke_script
    startup_script = _REPO / "scripts/ci/android-startup-navigation-tests.sh"
    subprocess.run(["bash", "-n", str(startup_script)], check=True)  # nosec: BAN-B607
    assert "scripts/android/test-background-recovery.py" in smoke_script
    assert "scripts/android/test-foreground-lifecycle.py" in smoke_script
    assert "-PgooglePlay=true" in workflow
    assert "set -euo pipefail" not in smoke_script
    subprocess.run(["bash", "-n"], input=smoke_script, text=True, check=True)
    assert "adb forward" in _SCRIPT.read_text(encoding="utf-8")


def test_smoke_launches_hk_package_and_retains_overrides():
    assignments = "\n".join(
        line
        for line in _SCRIPT.read_text().splitlines()
        if line.startswith(("PACKAGE=", "ACTIVITY="))
    )
    command = assignments + '\nprintf "%s\\n%s\\n" "$PACKAGE" "$ACTIVITY"'
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("MESHCHATNEXT_ANDROID_PACKAGE", "MESHCHATNEXT_ANDROID_ACTIVITY")
    }
    result = subprocess.check_output(["bash", "-c", command], env=env, text=True)
    assert result.splitlines() == [
        "com.haadkoe.meshchatnext",
        "com.haadkoe.meshchatnext/com.meshchatnext.MainActivity",
    ]
    env.update(
        MESHCHATNEXT_ANDROID_PACKAGE="example.app",
        MESHCHATNEXT_ANDROID_ACTIVITY="example.app/custom.Main",
    )
    result = subprocess.check_output(["bash", "-c", command], env=env, text=True)
    assert result.splitlines() == ["example.app", "example.app/custom.Main"]


def test_smoke_default_port_matches_android_server_and_keeps_override():
    import re

    java = (
        _REPO / "android/app/src/main/java/com/meshchatnext/MainActivity.java"
    ).read_text()
    server_port = re.search(r"SERVER_PORT\s*=\s*(\d+)", java).group(1)
    assignment = next(
        line
        for line in _SCRIPT.read_text().splitlines()
        if line.startswith("DEVICE_HTTP_PORT=")
    )
    command = assignment + '\nprintf "%s" "$DEVICE_HTTP_PORT"'
    env = {k: v for k, v in os.environ.items() if k != "MESHCHATNEXT_SMOKE_DEVICE_PORT"}
    assert (
        subprocess.check_output(["bash", "-c", command], env=env, text=True)
        == server_port
    )
    env["MESHCHATNEXT_SMOKE_DEVICE_PORT"] = "18999"
    assert (
        subprocess.check_output(["bash", "-c", command], env=env, text=True) == "18999"
    )


def test_background_recovery_refuses_physical_device_before_invoking_adb(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(_REPO / "scripts/android/test-background-recovery.py"),
            "--serial",
            "192.168.0.33:41865",
            "--adb",
            str(tmp_path / "must-not-run-adb"),
            "--report",
            str(tmp_path / "must-not-exist.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "Only an explicitly selected emulator is permitted" in result.stderr
    assert not (tmp_path / "must-not-exist.json").exists()


@pytest.mark.parametrize(
    "serial,extra",
    [
        ("192.168.0.33:41865", []),
        ("emulator-invalid", []),
        ("emulator-5592", ["--host-port", "1"]),
    ],
)
def test_foreground_lifecycle_rejects_unsafe_targets_before_adb(
    tmp_path, serial, extra
):
    result = subprocess.run(
        [
            sys.executable,
            str(_REPO / "scripts/android/test-foreground-lifecycle.py"),
            "--serial",
            serial,
            "--adb",
            str(tmp_path / "must-not-run-adb"),
            "--report",
            str(tmp_path / "must-not-exist.json"),
            *extra,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert not (tmp_path / "must-not-exist.json").exists()


@pytest.mark.parametrize("serial", ["physical", "192.168.0.33:41865", "emulator-5554"])
def test_smoke_requires_emulator_before_install(tmp_path, serial):
    marker = tmp_path / "commands"
    adb = tmp_path / "adb"
    adb.write_text('#!/bin/sh\necho "$*" >> "$MARKER"\necho 0\n')
    adb.chmod(0o700)
    env = dict(
        os.environ,
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
        ANDROID_SERIAL=serial,
        MARKER=str(marker),
    )
    for script in (_SCRIPT, _SCRIPT.with_name("android-startup-navigation-tests.sh")):
        result = subprocess.run(
            ["bash", str(script), str(adb), str(adb)],
            env=env,
            capture_output=True,
            timeout=5,
        )
        assert result.returncode != 0
    commands = marker.read_text().splitlines() if marker.exists() else []
    assert commands == (
        ["shell getprop ro.kernel.qemu"] * 2 if serial.startswith("emulator-") else []
    )
