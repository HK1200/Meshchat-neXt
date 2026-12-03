"""Emulator fixtures must never leak a background exemption after a failure."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

SPEC = spec_from_file_location(
    "android_background_recovery",
    Path(__file__).resolve().parents[2] / "scripts/android/test-background-recovery.py",
)
recovery = module_from_spec(SPEC)
SPEC.loader.exec_module(recovery)
PACKAGE = "com.haadkoe.meshchatnext"


class BatteryPolicyDevice:
    def __init__(self, entries=(), *, refuse_grant=False, refuse_revoke=False):
        self.entries = set(entries)
        self.mutations = []
        self.refuse_grant = refuse_grant
        self.refuse_revoke = refuse_revoke

    def __call__(self, *args):
        assert args[:4] == ("shell", "dumpsys", "deviceidle", "whitelist")
        if len(args) == 4:
            return "\n".join(
                f"user,{name},10167" for name in sorted(self.entries)
            ).encode()
        assert len(args) == 5
        operation = args[4]
        self.mutations.append(operation)
        if operation.startswith("+") and not self.refuse_grant:
            self.entries.add(operation[1:])
        elif operation.startswith("-") and not self.refuse_revoke:
            self.entries.discard(operation[1:])
        return b""


def test_default_policy_is_observed_without_granting_access():
    device = BatteryPolicyDevice({PACKAGE + ".other"})
    report = {"ok": True}
    with recovery.background_battery_access(device, PACKAGE, report):
        assert PACKAGE not in device.entries
    assert device.mutations == []
    assert report["background_battery_access_before"] is False
    assert report["background_battery_access_granted_for_test"] is False
    assert report["original_background_battery_policy_restored"] is True


def test_existing_exemption_is_preserved_even_when_test_raises():
    device = BatteryPolicyDevice({PACKAGE, "org.other.app"})
    report = {"ok": False}
    with pytest.raises(RuntimeError, match="backend failed"):
        with recovery.background_battery_access(device, PACKAGE, report, grant=True):
            raise RuntimeError("backend failed")
    assert device.entries == {PACKAGE, "org.other.app"}
    assert device.mutations == []
    assert report["background_battery_access_before"] is True


@pytest.mark.parametrize("fails", [False, True])
def test_temporary_grant_is_removed_after_success_or_failure(fails):
    device = BatteryPolicyDevice({"org.other.app"})
    report = {"ok": not fails}
    try:
        with recovery.background_battery_access(device, PACKAGE, report, grant=True):
            assert PACKAGE in device.entries
            if fails:
                raise RuntimeError("backend failed")
    except RuntimeError:
        assert fails
    assert device.entries == {"org.other.app"}
    assert device.mutations == ["+" + PACKAGE, "-" + PACKAGE]
    assert report["background_battery_access_granted_for_test"] is True
    assert report["original_background_battery_policy_restored"] is True


def test_rejected_grant_cannot_be_reported_as_configured_access():
    device = BatteryPolicyDevice(refuse_grant=True)
    report = {"ok": False}
    with pytest.raises(RuntimeError, match="was not granted"):
        with recovery.background_battery_access(device, PACKAGE, report, grant=True):
            pytest.fail("An unconfigured recovery test must not run")
    assert not device.entries
    assert report["background_battery_access_granted_for_test"] is False
    assert report["original_background_battery_policy_restored"] is True


def test_failed_cleanup_fails_the_test_even_if_backend_recovered():
    device = BatteryPolicyDevice(refuse_revoke=True)
    report = {"ok": True}
    with pytest.raises(RuntimeError, match="was not restored"):
        with recovery.background_battery_access(device, PACKAGE, report, grant=True):
            pass
    assert report["ok"] is False
    assert report["battery_policy_cleanup_error"] == "RuntimeError"
    assert "original_background_battery_policy_restored" not in report


@pytest.mark.parametrize(
    "serial", ["86921e78", "192.168.0.33:41865", "emulator-not-a-number"]
)
def test_permission_fixture_rejects_physical_devices_before_any_adb_command(
    monkeypatch, tmp_path, serial
):
    import sys

    def unexpected_adb(*args, **kwargs):
        pytest.fail("No ADB command is allowed before the emulator guard")

    monkeypatch.setattr(recovery.subprocess, "run", unexpected_adb)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "test-background-recovery.py",
            "--serial",
            serial,
            "--grant-background-battery-access",
            "--report",
            str(tmp_path / "proof.json"),
        ],
    )
    with pytest.raises(SystemExit) as error:
        recovery.main()
    assert error.value.code == 2
    assert not (tmp_path / "proof.json").exists()
