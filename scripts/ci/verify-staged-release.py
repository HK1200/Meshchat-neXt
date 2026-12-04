#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Require complete release packages/provenance while publication is disabled."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

BUILD_JOBS = (
    "frontend",
    "frontend-android",
    "android-release",
    "linux-release",
    "flatpak",
    "build-release",
    "collect-linux-slsa-subjects",
    "slsa-provenance-linux",
    "collect-desktop-slsa-subjects",
    "slsa-provenance-desktop",
    "collect-android-flatpak-slsa-subjects",
    "slsa-provenance-android-flatpak",
)
PUBLISH_JOBS = ("flatpak-ostree", "draft-github-release")


def verify(jobs: dict) -> dict:
    results = {
        name: jobs.get(name, {}).get("result") for name in (*BUILD_JOBS, *PUBLISH_JOBS)
    }
    failures = [name for name in BUILD_JOBS if results[name] != "success"]
    unexpected_publication = [
        name for name in PUBLISH_JOBS if results[name] != "skipped"
    ]
    return {
        "ok": not failures and not unexpected_publication,
        "jobs": results,
        "incomplete_build_jobs": failures,
        "publication_not_skipped": unexpected_publication,
        "stage_only": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = verify(json.loads(os.environ["STAGED_RELEASE_JOBS"]))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
