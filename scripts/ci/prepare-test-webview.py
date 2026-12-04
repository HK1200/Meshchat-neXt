#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Select a checksum-pinned AOSP WebView on disposable userdebug emulators.

API-30 factory images contain WebView 83, below the documented Chrome 111
minimum. This input is used only by CI, never bundled into an application or
installed on a physical device. The emulator and provider are destroyed with
its test job. Keep the original provider/version in the qualification report.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

MINIMUM_MAJOR = 111
COMMIT = "479929d2f7c4e3484903132afa864b1f68dd2705"
VERSION = "124.0.6367.219"
PACKAGE = "com.android.webview"
SHA256 = "b76f0b24f2f3f90dbbc7c23007721428b74eb0b2b969dc8315b5a9dc98469c8f"
GIT_BLOB = "8ff3cf2e8f65b4875a349b7102f0465f7f40d2b6"
URL = (
    "https://android.googlesource.com/platform/external/chromium-webview/+/"
    + COMMIT
    + "/prebuilt/x86_64/webview.apk?format=TEXT"
)


def current_provider(text: str) -> tuple[str, str]:
    match = re.search(
        r"Current WebView package \(name, version\):\s*\(([^,]+),\s*([\d.]+)\)", text
    )
    if not match:
        raise RuntimeError("Android did not identify its active WebView provider")
    return match[1], match[2]


def sdk_tool(name: str) -> str:
    existing = shutil.which(name)
    if existing:
        return existing
    sdk = Path(os.environ.get("ANDROID_SDK_ROOT") or os.environ["ANDROID_HOME"])
    versions = sorted((sdk / "build-tools").glob("*/" + name), reverse=True)
    if not versions:
        raise RuntimeError("Missing Android build tool: " + name)
    return str(versions[0])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument(
        "--apk", type=Path, default=Path("temp-tests/android-webview/webview.apk")
    )
    parser.add_argument(
        "--report", type=Path, default=Path("temp-tests/android-webview/proof.json")
    )
    args = parser.parse_args()
    if not re.fullmatch(r"emulator-\d+", args.serial):
        parser.error("Only an explicitly selected emulator is permitted")

    adb_bin = shutil.which("adb")
    if not adb_bin:
        raise RuntimeError("Android platform tools are required")

    def adb(*command: str) -> str:
        return subprocess.check_output(
            [adb_bin, "-s", args.serial, *command], text=True, timeout=120
        )

    if adb("shell", "getprop", "ro.kernel.qemu").strip() != "1":
        raise RuntimeError("Refusing to change WebView outside an emulator")
    before = current_provider(adb("shell", "dumpsys", "webviewupdate"))
    report = {
        "original_package": before[0],
        "original_version": before[1],
        "documented_minimum_major": MINIMUM_MAJOR,
        "test_emulator_only": True,
        "bundled_in_app": False,
        "provider_changed": False,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    if int(before[1].split(".")[0]) < MINIMUM_MAJOR:
        if adb("shell", "getprop", "ro.build.type").strip() not in ("userdebug", "eng"):
            raise RuntimeError("A test provider requires a disposable developer image")
        if adb("shell", "getprop", "ro.product.cpu.abi").strip() != "x86_64":
            raise RuntimeError("The pinned test provider is for x86_64 only")
        args.apk.parent.mkdir(parents=True, exist_ok=True)
        if not args.apk.exists():
            # Fixed HTTPS source at an immutable upstream commit; no user URL.
            with urllib.request.urlopen(URL, timeout=180) as response:  # noqa: S310  # nosec B310 - fixed immutable HTTPS URL
                encoded = response.read(400_000_001)
            if len(encoded) > 400_000_000:
                raise RuntimeError("Test browser exceeds its download bound")
            payload = base64.b64decode(encoded, validate=True)
            if hashlib.sha256(payload).hexdigest() != SHA256:
                raise RuntimeError("Official test WebView checksum does not match")
            temporary = args.apk.with_suffix(".pending")
            temporary.write_bytes(payload)
            temporary.replace(args.apk)
        payload = args.apk.read_bytes()
        if (
            hashlib.sha256(payload).hexdigest() != SHA256
            or hashlib.sha1(
                b"blob " + str(len(payload)).encode() + b"\0" + payload,
                usedforsecurity=False,
            ).hexdigest()
            != GIT_BLOB
        ):  # nosec B324: upstream Git object identity, plus SHA-256 above
            raise RuntimeError(
                "Cached test browser does not match the pinned upstream bytes"
            )
        subprocess.run(
            [sdk_tool("apksigner"), "verify", str(args.apk)], check=True, timeout=60
        )
        metadata = subprocess.check_output(
            [sdk_tool("aapt"), "dump", "badging", str(args.apk)], text=True, timeout=30
        )
        if (
            not metadata.startswith("package: name='" + PACKAGE + "'")
            or "versionName='" + VERSION + "'" not in metadata.splitlines()[0]
        ):
            raise RuntimeError("Pinned test browser package/version differs")
        if "Success" not in adb("install", "-r", "--no-incremental", str(args.apk)):
            raise RuntimeError("Pinned test browser installation failed")
        selection = adb(
            "shell", "cmd", "webviewupdate", "set-webview-implementation", PACKAGE
        )
        after = current_provider(adb("shell", "dumpsys", "webviewupdate"))
        if "Success" not in selection or after != (PACKAGE, VERSION):
            raise RuntimeError("Android did not select the verified test browser")
        report.update(
            provider_changed=True,
            selected_package=after[0],
            selected_version=after[1],
            upstream_commit=COMMIT,
            upstream_git_blob=GIT_BLOB,
            apk_sha256=SHA256,
        )
    else:
        report.update(selected_package=before[0], selected_version=before[1])
    report["ok"] = True
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
