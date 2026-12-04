# SPDX-License-Identifier: 0BSD
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/ci/verify-staged-release.py"
spec = importlib.util.spec_from_file_location("staged_release", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def baseline():
    return {
        **{name: {"result": "success"} for name in module.BUILD_JOBS},
        **{name: {"result": "skipped"} for name in module.PUBLISH_JOBS},
    }


def test_complete_unpublished_packages_pass(tmp_path):
    report = tmp_path / "proof.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report)],
        check=True,
        env={**os.environ, "STAGED_RELEASE_JOBS": json.dumps(baseline())},
    )
    result = json.loads(report.read_text())
    assert result["ok"]
    assert not result["incomplete_build_jobs"] and not result["publication_not_skipped"]


@pytest.mark.parametrize("job", module.BUILD_JOBS)
@pytest.mark.parametrize("state", ["failure", "cancelled", "skipped", None])
def test_no_missing_or_failed_package_can_pass(job, state):
    jobs = baseline()
    if state is None:
        del jobs[job]
    else:
        jobs[job]["result"] = state
    result = module.verify(jobs)
    assert not result["ok"] and result["incomplete_build_jobs"] == [job]


@pytest.mark.parametrize("job", module.PUBLISH_JOBS)
@pytest.mark.parametrize("state", ["success", "failure", "cancelled", None])
def test_attempted_or_unknown_publication_cannot_pass(job, state):
    jobs = baseline()
    jobs[job]["result"] = state
    result = module.verify(jobs)
    assert not result["ok"] and result["publication_not_skipped"] == [job]


def test_stage_mode_blocks_both_publishers_and_retains_all_build_requirements():
    workflow = yaml.safe_load(
        (REPO / ".github/workflows/build-release.yml").read_text()
    )
    jobs = workflow["jobs"]
    for name in module.PUBLISH_JOBS:
        assert "!inputs.stage_only" in jobs[name]["if"]
    gate = jobs["staged-artifact-gate"]
    assert set(gate["needs"]) == set(module.BUILD_JOBS + module.PUBLISH_JOBS)
    assert "inputs.stage_only" in gate["if"]
    assert all(
        "stage_only" not in jobs[name].get("if", "") for name in module.BUILD_JOBS
    )
