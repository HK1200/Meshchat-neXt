# SPDX-License-Identifier: 0BSD
"""Exercise the real draft layout with mixed package and diagnostic artifacts."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github/workflows/resume-release-draft.yml"


def test_resume_uploads_only_final_packages_with_canonical_auxiliary_names(tmp_path):
    workflow = yaml.safe_load(WORKFLOW.read_text())
    tag, run = "v0.1.38", "47331486665"
    suffix = f"{tag}-{run}"
    artifacts = {
        f"meshchatnext-android-apks-{suffix}": {"signed.apk": b"signed"},
        f"meshchatnext-android-release-{suffix}": {"unsigned-aligned.apk": b"unsigned"},
        f"meshchatnext-android-tests-{suffix}": {
            "output.bin": b"",
            "test.html": b"report",
        },
        f"meshchatnext-linux-release-x64-{suffix}": {
            "linux-x64.deb": b"x64",
            "meshchatnext-frontend.zip": b"x64-ui",
            "openvex.json": b"vex",
        },
        f"meshchatnext-linux-release-arm64-{suffix}": {
            "linux-arm64.deb": b"arm",
            "meshchatnext-frontend.zip": b"arm-ui",
            "openvex.json": b"vex",
        },
        f"meshchatnext-windows-{suffix}": {
            "windows.exe": b"win",
            "builder-debug.yml": b"debug",
        },
        f"meshchatnext-macos-{suffix}": {
            "mac-arm.dmg": b"arm",
            "builder-debug.yml": b"debug",
        },
        f"meshchatnext-macos-x64-{suffix}": {
            "mac-x64.dmg": b"mac",
            "builder-debug.yml": b"debug",
        },
        f"meshchatnext-linux-flatpak-{suffix}": {"linux.flatpak": b"flatpak"},
        f"meshchatnext-linux-{tag}.intoto.jsonl": {"linux.intoto.jsonl": b"provenance"},
    }
    selected = []
    for step in workflow["jobs"]["stage"]["steps"]:
        if not step.get("uses", "").startswith("actions/download-artifact@"):
            continue
        assert not step.get("continue-on-error", False)
        args = step["with"]
        expression = args.get("name", args.get("pattern", ""))
        expression = expression.replace("${{ inputs.tag }}", tag).replace(
            "${{ inputs.run_id }}", run
        )
        matches = [name for name in artifacts if fnmatch.fnmatchcase(name, expression)]
        assert matches, expression
        for name in matches:
            selected.append(name)
            destination = tmp_path / args["path"]
            if "pattern" in args and not args.get("merge-multiple", False):
                destination /= name
            destination.mkdir(parents=True, exist_ok=True)
            for filename, data in artifacts[name].items():
                (destination / filename).write_bytes(data)
    assert not any(
        "android-tests-" in name or "android-release-" in name for name in selected
    )
    assert (
        tmp_path / "release-payloads/meshchatnext-frontend.zip"
    ).read_bytes() == b"arm-ui"
    result = subprocess.run(
        [
            "bash",
            "scripts/ci/github-draft-release-upload-assets.sh",
            str(tmp_path / "release-payloads"),
        ],
        cwd=REPO,
        env={**os.environ, "TAG": "HEAD", "MESHCHATNEXT_DRAFT_NOTES_ONLY": "1"},
        capture_output=True,
        text=True,
        check=True,
    )
    notes = result.stdout
    # Only inspect the asset table: unrelated commit messages may mention a
    # diagnostic filename without making that file an upload candidate.
    checksums = notes.split("<summary><strong>SHA256 Checksums</strong></summary>", 1)[
        1
    ].split("</details>", 1)[0]
    for name in [
        "signed.apk",
        "linux-x64.deb",
        "linux-arm64.deb",
        "windows.exe",
        "mac-arm.dmg",
        "mac-x64.dmg",
        "linux.flatpak",
        "meshchatnext-frontend.zip",
        "openvex.json",
        "linux.intoto.jsonl",
    ]:
        assert f"| {name} |" in checksums
    for name in [
        "output.bin",
        "test.html",
        "unsigned-aligned.apk",
        "__meshchatnext-frontend.zip",
        "__openvex.json",
        "builder-debug.yml",
    ]:
        assert name not in checksums
