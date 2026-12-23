# SPDX-License-Identifier: 0BSD
"""Confirm historical timing alerts against the same revision on this runner."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from tests.backend.compare_benchmarks import compare, update_baseline

ROOT = Path(__file__).resolve().parents[2]
SUITE = "Meshchat neXt Backend Benchmarks"
REPOSITORY = "https://github.com/HK1200/Meshchat-neXt"
COMPATIBLE_INPUTS = (
    "pyproject.toml",
    "uv.lock",
    "tests/backend/benchmarking_utils.py",
    "tests/backend/run_comprehensive_benchmarks.py",
)


def reference_commit(path):
    """Read only an explicitly identified baseline from this repository."""
    path = Path(path)
    if path.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("The cached benchmark history is oversized")
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get("repoUrl") != REPOSITORY:
        raise ValueError("The benchmark history belongs to another repository")
    entries = data.get("entries", {}).get(SUITE)
    if not isinstance(entries, list) or not entries:
        raise ValueError("The cached history has no identified benchmark suite")
    commit = entries[-1].get("commit", {}).get("id")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("A complete baseline commit is required")
    return commit


def git_bytes(repo, *arguments):
    """Read exact committed inputs without running a shell."""
    return subprocess.check_output(
        ["git", "-C", str(repo), *arguments],
        timeout=45,
    )


def require_ancestor(repo, commit):
    """Never execute a cache-selected revision outside the current history."""
    actual = (
        git_bytes(repo, "rev-parse", "--verify", commit + "^{commit}").decode().strip()
    )
    if actual != commit:
        raise ValueError("The baseline is not an exact local commit")
    subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, "HEAD"],
        check=True,
        timeout=45,
    )


def require_compatible_inputs(repo, commit):
    """Use one environment only when dependencies and measurements match."""
    for name in COMPATIBLE_INPUTS:
        if git_bytes(repo, "show", commit + ":" + name) != (repo / name).read_bytes():
            raise ValueError("Same-runner reference inputs differ: " + name)


def extract_reference(repo, commit, destination):
    """Extract only the ancestor's app and benchmark sources into owned storage."""
    archive = git_bytes(
        repo,
        "archive",
        "--format=tar",
        commit,
        "--",
        "meshchatnext",
        "tests/backend",
        "tests/__init__.py",
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        for member in source.getmembers():
            path = Path(member.name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not (member.isfile() or member.isdir())
                or path.parts[0] not in {"meshchatnext", "tests"}
            ):
                raise ValueError("Unexpected reference archive entry")
        source.extractall(destination, filter="data")


def run_reference(repo, commit, output, log):
    """Measure the known ancestor with the same interpreter and dependencies."""
    require_compatible_inputs(repo, commit)
    temporary = repo / "temp-tests"
    temporary.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="benchmark-reference-", dir=temporary
    ) as folder:
        root = Path(folder)
        extract_reference(repo, commit, root)
        environment = dict(os.environ, PYTHONPATH=str(root), PYTHONNOUSERSITE="1")
        with log.open("wb") as stream:
            subprocess.run(
                [
                    sys.executable,
                    str(root / "tests/backend/run_comprehensive_benchmarks.py"),
                    "--runs",
                    "3",
                    "--json-output",
                    str(output.resolve()),
                ],
                cwd=root,
                env=environment,
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=240,
            )


def qualify(
    repo, current, previous, summary, output, log, proof_path, *, runner=run_reference
):
    """Retain historical evidence and require a real same-runner comparison."""
    proof = {"passed": False, "thresholds_changed": False, "reference_executed": False}
    try:
        commit = None
        if previous.is_file():
            commit = reference_commit(previous)
            require_ancestor(repo, commit)
            proof["baseline_commit"] = commit
        code, rows = compare(current, previous, summary_path=str(summary))
        proof["historical_gate_exit"] = code
        if code == 0:
            proof.update(passed=True, decision="historical_comparison_passed")
            return 0
        if any(row["status"] in {"REMOVED", "MISSING"} for row in rows):
            proof["decision"] = "coverage_failure"
            return code
        if commit is None:
            raise ValueError("A failed gate needs an identified baseline")
        require_compatible_inputs(repo, commit)
        original = summary.read_text()
        runner(repo, commit, output, log)
        proof["reference_executed"] = True
        code, _ = compare(current, output, summary_path=str(summary))
        comparison = summary.read_text()
        summary.write_text(
            original + "\nSame-runner ancestor: " + commit + "\n" + comparison
        )
        proof.update(
            passed=code == 0,
            decision="same_runner_comparison_passed"
            if code == 0
            else "confirmed_regression",
            reference_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
            current_sha256=hashlib.sha256(current.read_bytes()).hexdigest(),
            same_dependency_and_benchmark_inputs=True,
        )
        return code
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        proof.update(decision="reference_unavailable", error=str(error))
        print("Benchmark reference failed:", error, file=sys.stderr)
        return 1
    finally:
        proof_path.write_text(json.dumps(proof, indent=2) + "\n")


def main(argv=None, *, repo=ROOT, runner=run_reference):
    """Run the CI gate without weakening its existing coverage or thresholds."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Append the current measurements to --previous only after qualification",
    )
    args = parser.parse_args(argv)
    code = qualify(
        repo,
        args.current,
        args.previous,
        args.summary,
        args.current.with_name("bench_reference_results.json"),
        args.current.with_name("bench_reference_log.txt"),
        args.current.with_name("bench_reference_proof.json"),
        runner=runner,
    )
    # The ancestor comparison has already resolved any historical timing alerts.
    # Re-running the historical gate here would discard that decision.
    if code == 0 and args.update_baseline:
        update_baseline(
            args.current, args.previous, suite_name=SUITE, repo_url=REPOSITORY
        )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
