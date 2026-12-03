"""The real install gate must survive registry outages and fail closed on bad inputs."""

import hashlib
import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/ci/verify-alpine-package.py"


@pytest.fixture
def gate(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("alpine_gate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    return module


def seed(gate):
    rootfs = b"private test upstream archive"
    gate.ROOTFS_SHA256 = hashlib.sha256(rootfs).hexdigest()
    folder = gate.ROOT / "temp-tests/alpine-package-check/inputs"
    folder.mkdir(parents=True)
    (folder / gate.ROOTFS_NAME).write_bytes(rootfs)
    package = gate.ROOT / "candidate with spaces.apk"
    package.write_bytes(b"private test package")
    return folder, package


def fake_container(gate, monkeypatch):
    binary = gate.ROOT / "docker"
    binary.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "with open(os.environ['FAKE_DOCKER_TRACE'], 'a') as stream:\n"
        " stream.write(json.dumps(sys.argv[1:])+'\\n')\n"
        "raise SystemExit(int(os.environ.get('FAKE_DOCKER_RUN_EXIT','0')) "
        "if sys.argv[1]=='run' else "
        "int(os.environ.get('FAKE_DOCKER_BUILD_EXIT','0')) if sys.argv[1]=='build' else 0)\n"
    )
    binary.chmod(0o700)
    trace = gate.ROOT / "calls.jsonl"
    monkeypatch.setenv("PATH", str(gate.ROOT) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_DOCKER_TRACE", str(trace))
    return trace


def test_cached_altered_archive_never_reaches_the_container(gate, monkeypatch):
    folder, package = seed(gate)
    trace = fake_container(gate, monkeypatch)
    (folder / gate.ROOTFS_NAME).write_bytes(b"altered")
    with pytest.raises(ValueError, match="checksum mismatch"):
        gate.check_package(package, "docker")
    assert not trace.exists()
    assert (folder / gate.ROOTFS_NAME).read_bytes() == b"altered"


def test_real_install_failure_is_propagated_and_only_owned_names_are_removed(
    gate, monkeypatch
):
    _, package = seed(gate)
    trace = fake_container(gate, monkeypatch)
    monkeypatch.setenv("FAKE_DOCKER_RUN_EXIT", "42")
    with pytest.raises(subprocess.CalledProcessError) as error:
        gate.check_package(package, "docker")
    assert error.value.returncode == 42
    calls = [json.loads(line) for line in trace.read_text().splitlines()]
    build, run, remove_container, remove_image = calls
    assert build[:3] == ["build", "--network=none", "--tag"]
    assert run[-5:] == [
        "apk",
        "add",
        "--allow-untrusted",
        "--no-cache",
        "/p/package.apk",
    ]
    assert "--pull=never" in run
    assert remove_container == ["rm", "--force", run[run.index("--name") + 1]]
    assert remove_image == ["image", "rm", "--force", build[3]]
    assert not list((gate.ROOT / "temp-tests/alpine-package-check").glob("install-*"))
    assert package.read_bytes() == b"private test package"


def test_build_failure_preserves_its_exit_and_does_not_remove_an_existing_image(
    gate, monkeypatch
):
    _, package = seed(gate)
    trace = fake_container(gate, monkeypatch)
    monkeypatch.setenv("FAKE_DOCKER_BUILD_EXIT", "31")
    with pytest.raises(subprocess.CalledProcessError) as error:
        gate.check_package(package, "docker")
    assert error.value.returncode == 31
    calls = [json.loads(line) for line in trace.read_text().splitlines()]
    assert len(calls) == 1 and calls[0][0] == "build"


def test_a_successful_gate_uses_no_registry_pull_and_retains_only_checked_input(
    gate, monkeypatch
):
    folder, package = seed(gate)
    trace = fake_container(gate, monkeypatch)
    gate.check_package(package, "docker")
    calls = [json.loads(line) for line in trace.read_text().splitlines()]
    assert len(calls) == 4 and not any(call[0] == "pull" for call in calls)
    assert "--network=none" in calls[0]
    assert "--pull=never" in calls[1]
    assert sorted(p.name for p in folder.parent.iterdir()) == ["inputs"]
    assert gate.digest(folder / gate.ROOTFS_NAME) == gate.ROOTFS_SHA256


def test_oversized_download_leaves_no_usable_cache(gate, monkeypatch):
    class Response(io.BytesIO):
        def geturl(self):
            return gate.ROOTFS_URL

    monkeypatch.setattr(gate, "MAX_ROOTFS_BYTES", 4)
    monkeypatch.setattr(
        gate.urllib.request, "urlopen", lambda *a, **k: Response(b"12345")
    )
    cache = gate.ROOT / "cache"
    with pytest.raises(ValueError, match="Oversized"):
        gate.verified_rootfs(cache)
    assert not list(cache.iterdir())


def test_symlinked_parent_cannot_create_files_outside_the_checkout(gate, tmp_path):
    outside = tmp_path.parent / "outside-alpine-gate"
    outside.mkdir()
    (tmp_path / "cache-link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="in this checkout"):
        gate.verified_rootfs(tmp_path / "cache-link/new")
    assert not list(outside.iterdir())
