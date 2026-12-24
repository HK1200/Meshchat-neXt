# SPDX-License-Identifier: 0BSD
"""The reference can explain runner drift, never hide a real regression."""

import json
import subprocess

import pytest

from tests.backend.benchmark_reference import (
    COMPATIBLE_INPUTS,
    REPOSITORY,
    SUITE,
    extract_reference,
    main,
    qualify,
    reference_commit,
    require_ancestor,
    require_compatible_inputs,
)
from tests.backend.compare_benchmarks import REQUIRED_BENCHES


def git(repo, *arguments):
    return (
        subprocess.check_output(["git", "-C", str(repo), *arguments]).decode().strip()
    )


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Private benchmark fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    for name in (*COMPATIBLE_INPUTS, "tests/__init__.py", "meshchatnext/__init__.py"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Private benchmark fixture\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "baseline")
    commit = git(root, "rev-parse", "HEAD")
    (root / "unrelated.txt").write_text("head marker")
    git(root, "add", ".")
    git(root, "commit", "-qm", "head")
    return root, commit


def measurements(value):
    return [
        {"name": name, "unit": "ms", "value": value, "extra": "cv=0.01"}
        for name in sorted(REQUIRED_BENCHES)
    ]


def history(path, commit, value=20):
    path.write_text(
        json.dumps(
            {
                "repoUrl": REPOSITORY,
                "entries": {
                    SUITE: [{"commit": {"id": commit}, "benches": measurements(value)}],
                },
            }
        )
    )


def run_gate(tmp_path, repository, current=40, control=39, remove=None):
    repo, commit = repository
    previous = tmp_path / "previous.json"
    history(previous, commit)
    items = measurements(current)
    if remove:
        items = [row for row in items if row["name"] != remove]
    now = tmp_path / "current.json"
    now.write_text(json.dumps(items))
    proof = tmp_path / "proof.json"
    calls = []

    def runner(repo, selected, output, log):
        calls.append((repo, selected))
        output.write_text(json.dumps(measurements(control)))
        log.write_text("Private reference fixture")

    code = qualify(
        repo,
        now,
        previous,
        tmp_path / "summary.txt",
        tmp_path / "reference.json",
        tmp_path / "reference.log",
        proof,
        runner=runner,
    )
    return code, json.loads(proof.read_text()), calls


def test_runner_drift_requires_a_measured_identified_ancestor(tmp_path, repository):
    code, proof, calls = run_gate(tmp_path, repository)
    assert code == 0 and proof["passed"]
    assert proof["historical_gate_exit"] == 1
    assert proof["reference_executed"] and proof["thresholds_changed"] is False
    assert calls == [repository]
    assert proof["baseline_commit"] == repository[1]
    assert "Same-runner ancestor:" in (tmp_path / "summary.txt").read_text()
    assert "REGRESSION" in (tmp_path / "summary.txt").read_text()


def test_a_real_slowdown_still_fails_with_the_original_thresholds(tmp_path, repository):
    code, proof, calls = run_gate(tmp_path, repository, current=80, control=25)
    assert code == 1 and not proof["passed"] and len(calls) == 1
    assert proof["decision"] == "confirmed_regression"


def test_coverage_failure_never_uses_reference_to_pass(tmp_path, repository):
    code, proof, calls = run_gate(tmp_path, repository, remove="Get Contacts List")
    assert code == 1 and not proof["passed"] and calls == []
    assert proof["decision"] == "coverage_failure"


def test_fast_history_path_does_not_run_extra_benchmarks(tmp_path, repository):
    code, proof, calls = run_gate(tmp_path, repository, current=21)
    assert code == 0 and proof["decision"] == "historical_comparison_passed"
    assert proof["reference_executed"] is False and calls == []


@pytest.mark.parametrize("commit", ["main", "a" * 39, "a" * 40 + ";echo", "A" * 40])
def test_unidentified_or_nonliteral_revisions_are_rejected(tmp_path, commit):
    path = tmp_path / "history.json"
    history(path, commit)
    with pytest.raises(ValueError, match="complete baseline commit"):
        reference_commit(path)


def test_other_repository_history_is_rejected(tmp_path, repository):
    path = tmp_path / "history.json"
    history(path, repository[1])
    data = json.loads(path.read_text())
    data["repoUrl"] = "https://example.invalid/other/project"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="another repository"):
        reference_commit(path)


def test_unknown_commit_is_not_executed(repository):
    with pytest.raises(subprocess.CalledProcessError):
        require_ancestor(repository[0], "f" * 40)


def test_an_existing_unmerged_commit_is_not_executed(repository):
    repo, _ = repository
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "--orphan", "unmerged-fixture")
    git(repo, "commit", "-qm", "unmerged")
    unrelated = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", head)
    with pytest.raises(subprocess.CalledProcessError):
        require_ancestor(repo, unrelated)


@pytest.mark.parametrize("name", COMPATIBLE_INPUTS)
def test_changed_environment_or_measurement_disables_control(repository, name):
    repo, commit = repository
    (repo / name).write_text("changed input")
    with pytest.raises(ValueError, match="inputs differ"):
        require_compatible_inputs(repo, commit)


def test_exact_committed_app_sources_are_extracted(tmp_path, repository):
    repo, commit = repository
    destination = tmp_path / "reference"
    destination.mkdir()
    extract_reference(repo, commit, destination)
    assert (destination / "meshchatnext/__init__.py").read_bytes() == (
        repo / "meshchatnext/__init__.py"
    ).read_bytes()
    assert not (destination / "unrelated.txt").exists()
    assert not (destination / ".git").exists()


@pytest.mark.parametrize("value", [[], "broken history"])
def test_corrupt_history_is_not_replaced_with_a_fresh_baseline(tmp_path, value):
    path = tmp_path / "history.json"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        reference_commit(path)


@pytest.mark.parametrize(
    ("current", "control", "expected"),
    [(21, None, 0), (40, 39, 0), (80, 25, 1)],
)
def test_cache_follows_final_gate_once(
    tmp_path, repository, monkeypatch, current, control, expected
):
    repo, commit = repository
    head = git(repo, "rev-parse", "HEAD")
    monkeypatch.setenv("GITHUB_SHA", head)
    previous = tmp_path / "baseline.json"
    history(previous, commit)
    original = previous.read_bytes()
    now = tmp_path / "now.json"
    now.write_text(json.dumps(measurements(current)))

    def runner(root, selected, output, log):
        assert control is not None and selected == commit
        output.write_text(json.dumps(measurements(control)))

    code = main(
        [
            "--current",
            str(now),
            "--previous",
            str(previous),
            "--summary",
            str(tmp_path / "summary.txt"),
            "--update-baseline",
        ],
        repo=repo,
        runner=runner,
    )
    assert code == expected
    if expected:
        assert previous.read_bytes() == original
    else:
        entries = json.loads(previous.read_text())["entries"][SUITE]
        assert len(entries) == 2 and entries[0]["commit"]["id"] == commit
        assert reference_commit(previous) == head
        assert entries[-1]["benches"] == measurements(current)


def test_cache_bootstrap_and_read_only_default(tmp_path, repository, monkeypatch):
    repo, _ = repository
    head = git(repo, "rev-parse", "HEAD")
    monkeypatch.setenv("GITHUB_SHA", head)
    previous = tmp_path / "cache" / "baseline.json"
    now = tmp_path / "now.json"
    now.write_text(json.dumps(measurements(20)))
    args = [
        "--current",
        str(now),
        "--previous",
        str(previous),
        "--summary",
        str(tmp_path / "summary.txt"),
    ]
    assert main(args, repo=repo) == 0
    assert not previous.exists()
    assert main([*args, "--update-baseline"], repo=repo) == 0
    assert reference_commit(previous) == head
    original = previous.read_bytes()
    now.write_text(json.dumps(measurements(20)[1:]))
    assert main([*args, "--update-baseline"], repo=repo) == 1
    assert previous.read_bytes() == original
