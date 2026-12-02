# SPDX-License-Identifier: 0BSD
import hashlib
import runpy
import stat
import zipfile
from pathlib import Path

import pytest

module = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "scripts/ci/prepare-linux-candidate.py")
)


def entry(data=b"signed package"):
    return {
        "file": "candidate.deb",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def test_extracts_only_signed_package(tmp_path):
    archive = tmp_path / "original.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("release/candidate.deb", b"signed package")
        z.writestr("../../untrusted-extra", b"never extract")
    destination = tmp_path / "stage"
    destination.mkdir()
    assert module["extract_packages"](archive, destination, [entry()]) == [
        "candidate.deb"
    ]
    assert (destination / "candidate.deb").read_bytes() == b"signed package"
    assert not (tmp_path.parent / "untrusted-extra").exists()
    assert list(destination.iterdir()) == [destination / "candidate.deb"]


@pytest.mark.parametrize(
    "kind",
    ["traversal", "absolute", "symlink", "duplicate", "missing", "size", "digest"],
)
def test_rejects_untrusted_selected_members(tmp_path, kind):
    archive = tmp_path / "original.zip"
    with zipfile.ZipFile(archive, "w") as z:
        name = {
            "traversal": "../candidate.deb",
            "absolute": "/candidate.deb",
            "missing": "other.deb",
        }.get(kind, "candidate.deb")
        info = zipfile.ZipInfo(name)
        if kind == "symlink":
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, b"signed package" if kind != "size" else b"wrong")
        if kind == "duplicate":
            z.writestr("nested/candidate.deb", b"signed package")
    destination = tmp_path / "stage"
    destination.mkdir()
    expected = entry()
    if kind == "digest":
        expected["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        module["extract_packages"](archive, destination, [expected])


@pytest.mark.parametrize(
    "field,value",
    [
        ("head_sha", "other"),
        ("status", "in_progress"),
        ("conclusion", "failure"),
        ("path", ".github/workflows/other.yml"),
    ],
)
def test_rejects_unrelated_or_incomplete_build(field, value):
    run = {
        "head_sha": "expected",
        "status": "completed",
        "conclusion": "success",
        "path": ".github/workflows/build-release.yml",
    }
    module["validate_build"](run, "expected")
    run[field] = value
    with pytest.raises(ValueError):
        module["validate_build"](run, "expected")
