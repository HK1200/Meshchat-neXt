"""Exercise stale inventory rejection and preservation of existing attribution."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "frontend_license_guard", ROOT / "scripts/ci/check-frontend-license-metadata.py"
)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


@pytest.fixture
def fixture(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "name": "own-project",
                "devDependencies": {"dompurify": "3.5.0", "vue-i18n": "11.4.25"},
            }
        )
    )
    directory = tmp_path / guard.DATA
    directory.mkdir(parents=True)
    (directory / "licenses_frontend.json").write_text(
        json.dumps(
            [
                {"name": "dompurify", "version": "3.5.0"},
                {"name": "vue-i18n", "version": "11.4.14"},
            ]
        )
    )
    backend = b'[{"name":"upstream-python","license":"0BSD","version":"1.0"}]\n'
    (directory / "licenses_backend.json").write_bytes(backend)
    prefix = "Upstream project copyright\nPython dependencies\nupstream-python 1.0\n\n"
    suffix = "SIP upstream copyright\nAV1 upstream copyright\nCustom upstream license: keep every byte.\n"
    (directory / "THIRD_PARTY_NOTICES.txt").write_text(
        prefix
        + guard.MARKER
        + "vue-i18n 11.4.14\n  License: MIT\n  Author: original author\n\n"
        + suffix
    )
    graph = {
        "MIT": [
            {"name": "vue-i18n", "versions": ["11.4.25"], "author": "original author"},
            {"name": "dompurify", "versions": ["3.5.0"], "author": "DOMPurify authors"},
            {"name": "own-project", "versions": ["1.0.0"]},
        ]
    }
    return tmp_path, directory, backend, prefix, suffix, graph


def test_stale_version_is_rejected_without_writing(fixture):
    root, directory, *_ = fixture
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    with pytest.raises(ValueError, match="vue-i18n"):
        guard.validate(
            root, json.loads((directory / "licenses_frontend.json").read_text())
        )
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before


def test_actual_graph_updates_versions_and_keeps_every_other_notice(fixture):
    root, directory, backend, prefix, suffix, graph = fixture
    guard.refresh(root, graph)
    rows = json.loads((directory / "licenses_frontend.json").read_text())
    assert {r["name"]: r["version"] for r in rows} == {
        "dompurify": "3.5.0",
        "vue-i18n": "11.4.25",
    }
    assert (directory / "licenses_backend.json").read_bytes() == backend
    notices = (directory / "THIRD_PARTY_NOTICES.txt").read_text()
    assert notices.startswith(prefix + guard.MARKER)
    assert notices.endswith(suffix)
    assert "vue-i18n 11.4.25\n  License: MIT\n  Author: original author\n" in notices
    assert "vue-i18n 11.4.14" not in notices
    guard.validate(root, rows)


def test_bad_graph_cannot_partially_replace_the_old_files(fixture):
    root, directory, *_, graph = fixture
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    graph["MIT"][0]["versions"] = ["11.4.14"]
    with pytest.raises(ValueError, match="vue-i18n"):
        guard.refresh(root, graph)
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before


def test_repeated_refresh_keeps_the_notice_bytes_stable(fixture):
    root, directory, *_, graph = fixture
    guard.refresh(root, graph)
    first = {p.name: p.read_bytes() for p in directory.iterdir()}
    guard.refresh(root, graph)
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == first


def test_missing_critical_package_and_range_pins_fail_closed(fixture):
    root, _, *_, graph = fixture
    graph["MIT"] = [p for p in graph["MIT"] if p["name"] != "dompurify"]
    with pytest.raises(ValueError, match="dompurify"):
        guard.graph_rows(root, graph)
    package = json.loads((root / "package.json").read_text())
    package["devDependencies"]["dompurify"] = "^3.5.0"
    (root / "package.json").write_text(json.dumps(package))
    with pytest.raises(ValueError, match="exact"):
        guard.graph_rows(root, graph)


def test_missing_critical_declaration_is_rejected(fixture):
    root, directory, *_ = fixture
    package = json.loads((root / "package.json").read_text())
    del package["devDependencies"]["vue-i18n"]
    (root / "package.json").write_text(json.dumps(package))
    with pytest.raises(ValueError, match="declarations"):
        guard.validate(
            root, json.loads((directory / "licenses_frontend.json").read_text())
        )


def test_malformed_license_graph_keeps_original_files(fixture):
    root, directory, *_, graph = fixture
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    graph["MIT"].append("not a package record")
    with pytest.raises(ValueError, match="record"):
        guard.refresh(root, graph)
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
