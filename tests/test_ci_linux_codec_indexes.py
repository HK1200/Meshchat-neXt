"""Exercise hosted Ubuntu source recovery without network or root operations."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux apt bootstrap contract"
)
SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts/ci/github-install-linux-codecs.sh"
)


def invoke(
    tmp_path,
    *,
    ready=False,
    hosted=True,
    distro="Ubuntu",
    suite="resolute",
    arch="amd64",
    keyring=True,
    existing=None,
    fallback_fails=False,
    github=True,
    initial_fails=False,
):
    tools = tmp_path / "tools"
    tools.mkdir()
    phase = tmp_path / "recovered"
    log = tmp_path / "commands.jsonl"
    recovery = tmp_path / "recovery.sources"
    key = tmp_path / "archive-keyring.gpg"
    if keyring:
        key.write_bytes(b"public-keyring-fixture")
    if existing is not None:
        recovery.write_text(existing)
    commands = {
        "lsb_release": '#!/bin/sh\nif [ "$1" = -is ]; then echo "$CODEC_FIXTURE_DISTRO"; else echo "$CODEC_FIXTURE_SUITE"; fi\n',
        "dpkg": '#!/bin/sh\necho "$CODEC_FIXTURE_ARCH"\n',
        "apt-get": (
            "#!/usr/bin/python3\n"
            "import json,os,pathlib,sys\n"
            "args=sys.argv[1:]\n"
            'with open(os.environ["CODEC_FIXTURE_LOG"],"a") as f:f.write(json.dumps(args)+"\\n")\n'
            'fallback=any(a.startswith("Dir::Etc::sourcelist=") for a in args)\n'
            'if not fallback and "update" in args and os.environ["CODEC_FIXTURE_INITIAL_FAIL"] == "1":raise SystemExit(100)\n'
            'if fallback and "update" in args:\n'
            ' if os.environ["CODEC_FIXTURE_FAIL"] == "1":raise SystemExit(100)\n'
            ' pathlib.Path(os.environ["CODEC_FIXTURE_PHASE"]).touch()\n'
        ),
        "apt-cache": (
            "#!/usr/bin/python3\n"
            "import os,pathlib\n"
            'ready=os.environ["CODEC_FIXTURE_READY"]=="1" or pathlib.Path(os.environ["CODEC_FIXTURE_PHASE"]).exists()\n'
            'print("  Candidate: "+("1.0" if ready else "(none)"))\n'
        ),
    }
    for name, text in commands.items():
        file = tools / name
        file.write_text(text)
        file.chmod(0o755)
    env = dict(
        os.environ,
        PATH=str(tools) + ":/usr/bin:/bin",
        TMPDIR=str(tmp_path),
        GITHUB_ACTIONS="true" if github else "false",
        MESHCHATNEXT_CI_HOSTED="true" if hosted else "false",
        CODEC_FIXTURE_DISTRO=distro,
        CODEC_FIXTURE_SUITE=suite,
        CODEC_FIXTURE_ARCH=arch,
        CODEC_FIXTURE_LOG=str(log),
        CODEC_FIXTURE_PHASE=str(phase),
        CODEC_FIXTURE_READY="1" if ready else "0",
        CODEC_FIXTURE_FAIL="1" if fallback_fails else "0",
        CODEC_FIXTURE_INITIAL_FAIL="1" if initial_fails else "0",
    )
    # Only dependency adapters are overridden. The actual helper and policy run
    # unchanged; apt is an offline command fixture and install writes this temp.
    wrapper = (
        'source "$1"\nrun_priv() { "$@"; }\n'
        'codec_recovery_source() { printf "%s\\n" "$CODEC_FIXTURE_RECOVERY"; }\n'
        'codec_archive_keyring() { printf "%s\\n" "$CODEC_FIXTURE_KEYRING"; }\n'
        "codec_main\n"
    )
    env.update(CODEC_FIXTURE_RECOVERY=str(recovery), CODEC_FIXTURE_KEYRING=str(key))
    result = subprocess.run(
        ["/bin/bash", "-c", wrapper, "fixture", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    calls = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    return result, recovery, calls


def test_complete_indexes_install_without_source_changes(tmp_path):
    result, source, calls = invoke(tmp_path, ready=True)
    assert result.returncode == 0, result.stderr
    assert not source.exists()
    assert len(calls) == 2
    assert calls[-1][-3:] == ["libopus0", "libogg0", "libcodec2-dev"]
    assert all(
        not any(a.startswith("Dir::Etc::sourcelist=") for a in call) for call in calls
    )


@pytest.mark.parametrize(
    "suite,arch,host",
    [
        ("resolute", "amd64", "https://archive.ubuntu.com/ubuntu"),
        ("resolute", "arm64", "https://archive.ubuntu.com/ubuntu"),
        ("noble", "arm64", "https://ports.ubuntu.com/ubuntu-ports"),
    ],
)
def test_missing_indexes_use_signed_official_sources(tmp_path, suite, arch, host):
    result, source, calls = invoke(tmp_path, suite=suite, arch=arch)
    assert result.returncode == 0, result.stderr
    text = source.read_text()
    assert "URIs: " + host in text
    assert text.count("Signed-By: " + str(tmp_path / "archive-keyring.gpg")) == 2
    assert "Components: main universe" in text
    assert len(calls) == 3
    assert "install" in calls[-1] and calls[-1][-3:] == [
        "libopus0",
        "libogg0",
        "libcodec2-dev",
    ]
    assert any(a.startswith("Dir::Etc::sourcelist=") for a in calls[-1])
    assert "Dir::Etc::sourceparts=-" in calls[-1]
    assert not any(
        "Unauthenticated" in a or "AllowInsecure" in a for call in calls for a in call
    )
    assert "trusted=" not in text


@pytest.mark.parametrize(
    "settings",
    [
        {"hosted": False},
        {"github": False},
        {"distro": "Linuxmint"},
        {"suite": "invalid;command"},
        {"keyring": False},
        {"existing": "owner configuration\n"},
        {"fallback_fails": True},
    ],
)
def test_unsafe_or_failed_recovery_never_installs(tmp_path, settings):
    result, source, calls = invoke(tmp_path, **settings)
    assert result.returncode != 0
    assert not any("install" in call for call in calls)
    if "existing" in settings:
        assert source.read_text() == settings["existing"]
    elif not settings.get("fallback_fails"):
        assert not source.exists()


def test_failed_initial_refresh_can_recover_without_relaxing_authentication(tmp_path):
    result, source, calls = invoke(tmp_path, initial_fails=True)
    assert result.returncode == 0, result.stderr
    assert source.is_file()
    assert [call[-2:] for call in calls[:2]] == [["update", "-y"], ["update", "-y"]]
    assert all("APT::Update::Error-Mode=any" in call for call in calls)
    assert "install" in calls[-1]


def test_symlink_recovery_source_is_never_replaced_or_followed(tmp_path):
    owner_file = tmp_path / "owner.sources"
    owner_file.write_text("owner sources must stay unchanged\n")
    recovery = tmp_path / "recovery.sources"
    recovery.symlink_to(owner_file)
    result, source, calls = invoke(tmp_path)
    assert result.returncode != 0
    assert source.is_symlink()
    assert owner_file.read_text() == "owner sources must stay unchanged\n"
    assert not any("install" in call for call in calls)
