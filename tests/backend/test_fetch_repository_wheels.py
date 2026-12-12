# SPDX-License-Identifier: 0BSD

import importlib.util
from pathlib import Path
from unittest.mock import patch

_SCRIPT = Path("scripts/build/fetch_repository_wheels.py")
_SPEC = importlib.util.spec_from_file_location("fetch_repository_wheels", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
fetch_repository_wheels = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fetch_repository_wheels)


def test_partial_repository_mirror_fails_build(tmp_path):
    result = {
        "downloaded": ["rns"],
        "failed": {"lxmf": "pypi:PyPI wheel sha256 mismatch"},
    }
    with patch(
        "meshchatnext.src.backend.repository_server_manager.download_bundled_wheels_to_directory",
        return_value=result,
    ):
        status = fetch_repository_wheels.main(["--dest", str(tmp_path / "wheels")])

    assert status == 1


def test_complete_repository_mirror_keeps_successful_build(tmp_path):
    result = {"downloaded": ["rns", "lxmf"], "failed": {}}
    with patch(
        "meshchatnext.src.backend.repository_server_manager.download_bundled_wheels_to_directory",
        return_value=result,
    ):
        status = fetch_repository_wheels.main(["--dest", str(tmp_path / "wheels")])

    assert status == 0
