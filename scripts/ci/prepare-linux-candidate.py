#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Stage signed Linux candidates from a successful immutable Actions build.

Reads original build artifacts with actions:read, avoiding unpublished-release
write access. Only explicitly signed package names are extracted from the ZIPs.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from meshchatnext.src.update_rsm import verify_rsm


def validate_build(run: dict, source: str) -> None:
    if (
        run.get("head_sha") != source
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or run.get("path", "").split("@", 1)[0] != ".github/workflows/build-release.yml"
    ):
        raise ValueError(
            "Candidate must come from the successful matching release build"
        )


def extract_packages(
    archive: Path, destination: Path, entries: list[dict]
) -> list[str]:
    expected = {entry["file"]: entry for entry in entries}
    if len(expected) != len(entries) or any(
        Path(name).name != name for name in expected
    ):
        raise ValueError("Invalid or duplicate signed package name")
    found = []
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            name = PurePosixPath(member.filename).name
            if name not in expected:
                continue
            if (
                name in found
                or member.is_dir()
                or PurePosixPath(member.filename).is_absolute()
                or ".." in PurePosixPath(member.filename).parts
                or "\\" in member.filename
                or stat.S_ISLNK(member.external_attr >> 16)
            ):
                raise ValueError("Unsafe or duplicate candidate ZIP member")
            entry = expected[name]
            if member.file_size != entry["size"]:
                raise ValueError("Candidate ZIP package size mismatch")
            digest = hashlib.sha256()
            size = 0
            with source.open(member) as data, (destination / name).open("xb") as out:
                while chunk := data.read(1024 * 1024):
                    size += len(chunk)
                    if size > entry["size"]:
                        raise ValueError("Candidate package exceeded its signed size")
                    digest.update(chunk)
                    out.write(chunk)
            if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
                raise ValueError("Candidate package checksum mismatch")
            found.append(name)
    if set(found) != set(expected):
        raise ValueError("An explicitly signed candidate package is missing")
    return found


def main() -> None:
    tag = os.environ["RELEASE_TAG"]
    run_id = os.environ["RELEASE_RUN_ID"]
    repo = os.environ["GH_REPO"]
    signer = os.environ["NEXT_UPDATE_SIGNER_HASH"]
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("A coordinated version tag is required")
    if not run_id.isdecimal() or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("Invalid build run or repository")
    if not re.fullmatch(r"[0-9a-f]{32}", signer):
        raise ValueError("An explicit pinned signer is required")
    encoded = os.environ["SIGNED_LINUX_MANIFEST_BASE64"]
    if len(encoded) > 1_000_000:
        raise ValueError("Candidate manifest exceeds its cap")
    signed = base64.b64decode(encoded, validate=True)
    manifest = verify_rsm(signed, required_signer_hash=bytes.fromhex(signer))
    if manifest.get("tag") != tag:
        raise ValueError("Candidate signed tag mismatch")
    destination = Path("release-check")
    destination.mkdir(exist_ok=False)
    (destination / "latest.rsm").write_bytes(signed)
    (destination / "latest.json").write_text(json.dumps(manifest))
    verify = runpy.run_path(str(ROOT / "scripts/ci/verify-linux-release.py"))["verify"]
    verify(destination, signer, tag, manifest_only=True)

    gh_cli = shutil.which("gh")
    if not gh_cli:
        raise RuntimeError("The GitHub CLI is required for candidate artifacts")

    def api(path):
        return json.loads(
            subprocess.check_output(
                [gh_cli, "api", "repos/" + repo + "/" + path], text=True, timeout=60
            )
        )

    ref = api("git/ref/tags/" + tag)["object"]
    for _ in range(4):
        if ref["type"] != "tag":
            break
        ref = api("git/tags/" + ref["sha"])["object"]
    if ref["type"] != "commit":
        raise ValueError("Candidate tag did not resolve to a commit")
    validate_build(api("actions/runs/" + run_id), ref["sha"])
    artifacts = []
    for page in range(1, 11):
        rows = api(
            "actions/runs/" + run_id + "/artifacts?per_page=100&page=" + str(page)
        )["artifacts"]
        artifacts.extend(rows)
        if len(rows) < 100:
            break
    proof = []
    for build_arch, arch in [("x64", "x86_64"), ("arm64", "aarch64")]:
        name = f"meshchatnext-linux-release-{build_arch}-{tag}-{run_id}"
        matches = [a for a in artifacts if a["name"] == name and not a["expired"]]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous original Linux build artifact")
        artifact = matches[0]
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", artifact.get("digest", "")):
            raise ValueError("Original artifact has no verified digest")
        selected = [entry for entry in manifest["artifacts"] if entry["arch"] == arch]
        print(
            f"Verifying original {build_arch} artifact {artifact['id']} against the pinned manifest",
            flush=True,
        )
        with tempfile.TemporaryDirectory(prefix="linux-candidate-") as temporary:
            archive = Path(temporary) / "original.zip"
            with archive.open("wb") as out:
                subprocess.run(
                    [
                        gh_cli,
                        "api",
                        f"repos/{repo}/actions/artifacts/{artifact['id']}/zip",
                    ],
                    stdout=out,
                    check=True,
                    timeout=900,
                )
            actual = hashlib.file_digest(archive.open("rb"), "sha256").hexdigest()
            if (
                artifact["digest"] != "sha256:" + actual
                or archive.stat().st_size != artifact["size_in_bytes"]
            ):
                raise ValueError(
                    "Original Actions artifact bytes differ from its digest"
                )
            files = extract_packages(archive, destination, selected)
        proof.append(
            {
                "artifact_id": artifact["id"],
                "name": name,
                "sha256": actual,
                "packages": files,
            }
        )
    result = verify(destination, signer, tag)
    result.update(
        source=ref["sha"],
        release_run=int(run_id),
        original_artifacts=proof,
        pinned_signature_verified=True,
        draft_release_access_required=False,
        releases_written=False,
        source_tag_changed=False,
    )
    (destination / "candidate-source-proof.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
