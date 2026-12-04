# SPDX-License-Identifier: 0BSD
import hashlib
import importlib.util
import zipfile
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts/ci/verify-desktop-candidate-runtime.py"
)
spec = importlib.util.spec_from_file_location("desktop_candidate_runtime", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SOURCE = "a" * 40


def fixture():
    run = {
        "id": 123,
        "head_sha": SOURCE,
        "head_branch": "v0.1.38",
        "event": "workflow_dispatch",
        "path": ".github/workflows/build-release.yml",
        "status": "completed",
        "conclusion": "success",
    }
    artifact = {
        "name": "meshchatnext-windows-v0.1.38-123",
        "digest": "sha256:" + "b" * 64,
        "expired": False,
        "workflow_run": {"id": 123, "head_sha": SOURCE},
    }
    return run, {"total_count": 1, "artifacts": [artifact]}


def test_exact_successful_original_release_is_accepted():
    run, listing = fixture()
    assert (
        module.validate(run, listing, "v0.1.38", SOURCE, "windows", SOURCE)
        == listing["artifacts"][0]
    )


@pytest.mark.parametrize(
    "change",
    [
        {"head_sha": "b" * 40},
        {"head_branch": "main"},
        {"event": "pull_request"},
        {"path": "other.yml"},
        {"status": "in_progress"},
        {"conclusion": "failure"},
        {"conclusion": "cancelled"},
    ],
)
def test_wrong_or_unfinished_build_is_rejected(change):
    run, listing = fixture()
    run.update(change)
    with pytest.raises(ValueError):
        module.validate(run, listing, "v0.1.38", SOURCE, "windows", SOURCE)


@pytest.mark.parametrize(
    "change",
    [
        {"expired": True},
        {"digest": None},
        {"digest": "sha256:short"},
        {"workflow_run": {"id": 456, "head_sha": SOURCE}},
        {"workflow_run": {"id": 123, "head_sha": "b" * 40}},
        {"name": "from-another-build"},
    ],
)
def test_unbound_or_expired_artifact_is_rejected(change):
    run, listing = fixture()
    listing["artifacts"][0].update(change)
    with pytest.raises(ValueError):
        module.validate(run, listing, "v0.1.38", SOURCE, "windows", SOURCE)


def test_moved_tag_and_partial_or_duplicate_inventory_are_rejected():
    run, listing = fixture()
    with pytest.raises(ValueError):
        module.validate(run, listing, "v0.1.38", SOURCE, "windows", "b" * 40)
    for value in [
        {"total_count": 2, "artifacts": listing["artifacts"]},
        {"total_count": 2, "artifacts": listing["artifacts"] * 2},
    ]:
        with pytest.raises(ValueError):
            module.validate(run, value, "v0.1.38", SOURCE, "windows", SOURCE)


@pytest.mark.parametrize(
    "name", ["../escape.exe", "/absolute.exe", "C:/absolute.exe", "folder\\escape.exe"]
)
def test_original_archive_cannot_extract_unsafe_paths(tmp_path, name):
    archive = tmp_path / "original.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(name, b"synthetic")
    digest = "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="Unsafe"):
        module.extract_original(archive, tmp_path / "out", digest)
    assert not (tmp_path / "escape.exe").exists()


def test_digest_rejected_before_any_archive_content_is_written(tmp_path):
    archive = tmp_path / "original.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("safe.exe", b"synthetic")
    with pytest.raises(ValueError, match="digest mismatch"):
        module.extract_original(archive, tmp_path / "out", "sha256:" + "0" * 64)
    assert not (tmp_path / "out").exists()


def test_verified_archive_bytes_are_preserved_and_extracted(tmp_path):
    archive = tmp_path / "original.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("safe.exe", b"synthetic")
    expected = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert (
        module.extract_original(archive, tmp_path / "out", "sha256:" + expected)
        == expected
    )
    assert (tmp_path / "out/safe.exe").read_bytes() == b"synthetic"
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == expected
