"""Exercise checksum-verified bootstrap without an optional unzip executable."""

import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or Path("/etc/alpine-release").exists(),
    reason="Offline Windows/GNU installer contract uses a GNU/Linux test host",
)
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/github-install-uv.sh"
VERSION = "0.13.6"


def bootstrap(tmp_path, *, windows=True, damaged_checksum=False):
    tools = tmp_path / "tool-path"
    tools.mkdir()
    for command in [
        "dirname",
        "tr",
        "mktemp",
        "rm",
        "awk",
        "sha256sum",
        "mkdir",
        "install",
        "find",
        "head",
        "tar",
        "gzip",
    ]:
        (tools / command).symlink_to(shutil.which(command))
    (tools / "python").symlink_to(sys.executable)
    assert shutil.which("unzip", path=str(tools)) is None
    wrappers = {
        "uname": '#!/bin/sh\nif [ "$1" = -s ]; then echo "$UV_FIXTURE_OS"; else echo x86_64; fi\n',
        "curl": (
            "#!/usr/bin/python3\n"
            "import os, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            'prefix = "https://github.com/astral-sh/uv/releases/download/0.13.6/"\n'
            "assert args[-1].startswith(prefix)\n"
            "name = args[-1][len(prefix):]\n"
            "assert pathlib.Path(name).name == name\n"
            'source = pathlib.Path(os.environ["UV_FIXTURE_ASSETS"]) / name\n'
            'pathlib.Path(args[args.index("-o") + 1]).write_bytes(source.read_bytes())\n'
        ),
    }
    for name, content in wrappers.items():
        file = tools / name
        file.write_text(content)
        file.chmod(0o755)
    assets = tmp_path / "assets with spaces"
    assets.mkdir()
    suffix = ".exe" if windows else ""
    files = {
        "uv" + suffix: b"#!/bin/sh\nprintf 'uv 0.13.6 (offline fixture)\\n'\n",
        "uvx" + suffix: b"#!/bin/sh\nprintf 'uvx 0.13.6 (offline fixture)\\n'\n",
    }
    name = (
        "uv-x86_64-pc-windows-msvc.zip"
        if windows
        else "uv-x86_64-unknown-linux-gnu.tar.gz"
    )
    archive = assets / name
    if windows:
        with zipfile.ZipFile(archive, "w") as stream:
            for file, content in files.items():
                stream.writestr("bundle/" + file, content)
    else:
        with tarfile.open(archive, "w:gz") as stream:
            for file, content in files.items():
                info = tarfile.TarInfo("bundle/" + file)
                info.size = len(content)
                info.mode = 0o755
                stream.addfile(info, io.BytesIO(content))
    digest = (
        "0" * 64
        if damaged_checksum
        else hashlib.sha256(archive.read_bytes()).hexdigest()
    )
    (assets / (name + ".sha256")).write_text(digest + "  " + name + "\n")
    installed = tmp_path / "installed tools"
    installed.mkdir()
    path_file = tmp_path / "github path"
    env = dict(
        os.environ,
        PATH=str(tools),
        TMPDIR=str(tmp_path),
        UV_VERSION=VERSION,
        UV_INSTALL_DIR=str(installed),
        UV_FIXTURE_OS="MINGW64_NT" if windows else "Linux",
        UV_FIXTURE_ASSETS=str(assets),
        GITHUB_PATH=str(path_file),
        GITHUB_TOKEN="",
        GH_TOKEN="",
        BASH_ENV="",
    )
    result = subprocess.run(
        ["/bin/bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return result, installed, path_file, files


def test_windows_zip_bootstraps_without_unzip(tmp_path):
    result, installed, path_file, files = bootstrap(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    for file, expected in files.items():
        assert (installed / file).read_bytes() == expected
        assert os.access(installed / file, os.X_OK)
    assert str(installed) in path_file.read_text().splitlines()
    assert "SHA256 verified:" in result.stdout
    assert "uv 0.13.6 (offline fixture)" in result.stdout


def test_altered_windows_archive_stops_before_install(tmp_path):
    result, installed, path_file, _ = bootstrap(tmp_path, damaged_checksum=True)
    assert result.returncode != 0
    assert "SHA256 verification failed" in result.stderr
    assert list(installed.iterdir()) == []
    assert not path_file.exists()


def test_linux_tar_bootstrap_keeps_its_existing_path(tmp_path):
    result, installed, path_file, files = bootstrap(tmp_path, windows=False)
    assert result.returncode == 0, result.stdout + result.stderr
    for file, expected in files.items():
        assert (installed / file).read_bytes() == expected
    assert str(installed) in path_file.read_text().splitlines()
