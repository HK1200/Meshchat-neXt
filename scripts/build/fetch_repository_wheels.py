#!/usr/bin/env python3
"""Download repository bundled wheels at build time (offline-first installs).

Wheels are written to meshchatnext/public/repository-server-bundled/bundled so they
ship with the same artifact layout as the Vite output. At runtime,
RepositoryServerManager
copies any missing *.whl files from that directory into each identity's
repository-server/bundled folder (no network required).

The PyPI/sdist wheel intentionally omits this tree (see MANIFEST.in and
tool.setuptools.exclude-package-data). Use this script for desktop or
Android builds, or refresh bundled wheels when online. If
dist/meshchat_next-*.whl exists at the project root, it is copied into
the bundled directory after PyPI downloads so the shipped wheel matches this
tree.

Usage::

    python3 scripts/build/fetch_repository_wheels.py [--dest DIR]

Environment::

    MESHCHATNEXT_SKIP_REPOSITORY_WHEELS_FETCH  If 1/true, exit without downloading.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_DEST = (
    Path(__file__).resolve().parent.parent.parent
    / "meshchatnext"
    / "public"
    / "repository-server-bundled"
    / "bundled"
)


def _is_truthy(value: str | None) -> bool:
    return value is not None and value.strip().lower() in {"1", "true", "yes", "on"}


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if _is_truthy(os.environ.get("MESHCHATNEXT_SKIP_REPOSITORY_WHEELS_FETCH")):
        logger.info(
            "Skipping repository wheels fetch (MESHCHATNEXT_SKIP_REPOSITORY_WHEELS_FETCH)."
        )
        return 0

    repo_root = Path(__file__).resolve().parent.parent.parent
    rr = str(repo_root)
    if rr not in sys.path:
        sys.path.insert(0, rr)

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--dest",
        type=Path,
        default=DEFAULT_DEST,
        help=f"Output directory (default: {DEFAULT_DEST})",
    )
    args = parser.parse_args(argv)
    dest: Path = args.dest.resolve()

    if _is_truthy(os.environ.get("MESHCHATNEXT_OFFLINE_BUILD")):
        if dest.is_dir() and any(dest.glob("*.whl")):
            logger.info(
                "MESHCHATNEXT_OFFLINE_BUILD=1 and repository bundled wheels already present; skipping fetch."
            )
            return 0
        logger.error(
            "MESHCHATNEXT_OFFLINE_BUILD=1 but repository bundled wheels are missing at %s",
            dest,
        )
        return 1

    from meshchatnext.src.backend.repository_server_manager import (
        download_bundled_wheels_to_directory,
    )

    dest.mkdir(parents=True, exist_ok=True)
    for old in dest.glob("*.whl"):
        try:
            old.unlink()
        except OSError as e:
            logger.warning("Could not remove %s: %s", old, e)

    result = download_bundled_wheels_to_directory(dest)
    failed = result.get("failed") or {}
    ok = result.get("downloaded") or []
    if failed:
        for pkg, msg in failed.items():
            logger.error("%s: %s", pkg, msg[:500])
    if ok:
        logger.info("Repository wheels OK: %s", ", ".join(ok))
    if failed:
        logger.error(
            "Repository wheels fetch failed (%d ok, %d failed); refusing a partial mirror.",
            len(ok),
            len(failed),
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
