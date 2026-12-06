"""Reject unreviewed or altered tool downloads before extraction or privileges."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux tool installer contract"
)


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/setup-tinygo.sh"


def run_installer(tmp_path, version="0.42.0", arch="x86_64", existing_version=None):
    tools = tmp_path / "bin"
    tools.mkdir()
    for command in ["dirname", "mktemp", "rm", "sha256sum", "grep"]:
        (tools / command).symlink_to(Path("/usr/bin") / command)
    wrappers = {
        "uname": '#!/bin/sh\nprintf "%s\\n" "$TINYGO_TEST_ARCH"\n',
        "curl": '#!/usr/bin/python3\nimport os, pathlib, sys\nargs=sys.argv[1:]\npathlib.Path(os.environ["TINYGO_TEST_DOWNLOAD_LOG"]).write_text(args[-1])\npathlib.Path(args[args.index("-o")+1]).write_bytes(b"altered archive bytes")\n',
        "tar": '#!/usr/bin/python3\nimport os,pathlib\npathlib.Path(os.environ["TINYGO_TEST_EXTRACT_LOG"]).write_text("unexpected extraction")\nraise SystemExit(92)\n',
    }
    if existing_version:
        wrappers["tinygo"] = (
            "#!/usr/bin/python3\nprint("
            + repr("tinygo version " + existing_version + " linux/custom")
            + ")\n"
        )
    for name, source in wrappers.items():
        executable = tools / name
        executable.write_text(source)
        executable.chmod(0o755)
    env = dict(
        os.environ,
        PATH=str(tools),
        TMPDIR=str(tmp_path),
        TINYGO_INSTALL_ROOT=str(tmp_path / "installed"),
        TINYGO_TEST_ARCH=arch,
        TINYGO_TEST_DOWNLOAD_LOG=str(tmp_path / "downloaded-url"),
        TINYGO_TEST_EXTRACT_LOG=str(tmp_path / "extracted"),
    )
    result = subprocess.run(
        ["/bin/sh", str(SCRIPT), version],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if existing_version:
        assert result.returncode == 0
    else:
        assert result.returncode != 0
    assert not (tmp_path / "extracted").exists()
    assert not (tmp_path / "installed").exists()
    return result


@pytest.mark.parametrize(
    "arch,filename",
    [
        ("x86_64", "tinygo0.42.0.linux-amd64.tar.gz"),
        ("aarch64", "tinygo0.42.0.linux-arm64.tar.gz"),
    ],
)
def test_altered_release_never_reaches_extraction(tmp_path, arch, filename):
    result = run_installer(tmp_path, arch=arch)
    assert "FAILED" in result.stdout + result.stderr
    assert (tmp_path / "downloaded-url").read_text() == (
        "https://github.com/tinygo-org/tinygo/releases/download/v0.42.0/" + filename
    )


@pytest.mark.parametrize("version,arch", [("0.42.99", "x86_64"), ("0.42.0", "riscv64")])
def test_unreviewed_release_or_architecture_never_downloads(tmp_path, version, arch):
    result = run_installer(tmp_path, version=version, arch=arch)
    assert "No reviewed TinyGo checksum" in result.stderr
    assert not (tmp_path / "downloaded-url").exists()


def test_existing_matching_tool_needs_no_download_on_another_architecture(tmp_path):
    result = run_installer(tmp_path, arch="riscv64", existing_version="0.42.0")
    assert "already installed" in result.stdout
    assert not (tmp_path / "downloaded-url").exists()
