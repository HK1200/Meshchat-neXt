#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Refresh/check bundled frontend versions without changing upstream notices."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path("meshchatnext/src/backend/data")
MARKER = "Node dependencies\n-----------------\n"
CRITICAL = ("dompurify", "vue-i18n")
EXACT = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")


def validate(root: Path, rows: list[dict]) -> None:
    package = json.loads((root / "package.json").read_text())
    declarations = {
        **package.get("dependencies", {}),
        **package.get("devDependencies", {}),
    }
    if set(CRITICAL).difference(declarations):
        raise ValueError("Critical frontend dependency declarations are missing")
    versions: dict[str, set[str]] = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("name"), str)
            or not isinstance(row.get("version"), str)
        ):
            raise ValueError("Invalid bundled frontend license row")
        versions.setdefault(row["name"], set()).add(row["version"])
    for name, version in declarations.items():
        if name in CRITICAL and not EXACT.fullmatch(version):
            raise ValueError(f"{name} must have an exact frontend version pin")
        if EXACT.fullmatch(version) and (name in CRITICAL or name in versions):
            if version not in versions.get(name, set()):
                raise ValueError(
                    f"Bundled license metadata for {name} does not match {version}"
                )


def graph_rows(root: Path, graph: dict) -> list[dict]:
    own = json.loads((root / "package.json").read_text())["name"]
    records: dict[tuple[str, str], dict] = {}
    if not isinstance(graph, dict):
        raise ValueError("Expected a pnpm license graph")
    for license_name, packages in graph.items():
        if not isinstance(packages, list):
            raise ValueError("Invalid pnpm license group")
        for package in packages:
            if not isinstance(package, dict):
                raise ValueError("Invalid pnpm package record")
            name, versions = package.get("name"), package.get("versions")
            if (
                not isinstance(name, str)
                or not isinstance(versions, list)
                or not versions
            ):
                raise ValueError("Invalid pnpm package versions")
            if name == own:
                continue
            author = package.get("author") or "-"
            if isinstance(author, dict):
                author = author.get("name") or "-"
            if not isinstance(author, str):
                author = str(author)
            for version in versions:
                if not isinstance(version, str):
                    raise ValueError("Invalid pnpm package version")
                records[name, version] = {
                    "name": name,
                    "version": version,
                    "author": author,
                    "license": package.get("license") or license_name,
                }
    rows = sorted(
        records.values(), key=lambda row: (row["name"].lower(), row["version"])
    )
    validate(root, rows)
    return rows


def replace_inventory(notices: str, rows: list[dict]) -> str:
    if notices.count(MARKER) != 1:
        raise ValueError("Expected the existing Node notice section")
    prefix, old = notices.split(MARKER, 1)
    lines = old.splitlines(keepends=True)
    index = 0
    while index < len(lines):
        if not lines[index].strip() or lines[index].strip() == "No entries.":
            index += 1
            continue
        if (
            index + 2 < len(lines)
            and not lines[index].startswith(" ")
            and lines[index + 1].startswith("  License: ")
            and lines[index + 2].startswith("  Author: ")
        ):
            index += 3
            continue
        break
    # Preserve the backend section and every following native/custom notice
    # verbatim. Only the generated three-line Node inventory is replaced.
    suffix = "".join(lines[index:])
    inventory = "".join(
        f"{row['name']} {row['version']}\n  License: {row['license']}\n  Author: {row['author']}\n"
        for row in rows
    )
    return prefix + MARKER + inventory + "\n" + suffix


def atomic(path: Path, value: str) -> None:
    if path.read_text() == value:
        return
    mode = path.stat().st_mode & 0o777
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix="." + path.name,
        delete=False,
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.chmod(mode)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def refresh(root: Path, graph: dict) -> None:
    rows = graph_rows(root, graph)
    directory = root / DATA
    notice = directory / "THIRD_PARTY_NOTICES.txt"
    updated = replace_inventory(notice.read_text(), rows)
    atomic(
        directory / "licenses_frontend.json",
        json.dumps(rows, indent=4, ensure_ascii=False) + "\n",
    )
    atomic(notice, updated)
    validate(root, json.loads((directory / "licenses_frontend.json").read_text()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument(
        "--graph",
        type=Path,
        help="Previously captured pnpm license graph, for local preparation",
    )
    args = parser.parse_args()
    if args.graph and not args.refresh:
        parser.error("--graph is only meaningful with --refresh")
    if args.refresh:
        if args.graph:
            graph = json.loads(args.graph.read_text())
        else:
            result = subprocess.run(
                [
                    os.environ.get("MESHCHATNEXT_LICENSE_PNPM", "pnpm"),
                    "licenses",
                    "list",
                    "--json",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                check=True,
                timeout=120,
            )
            graph = json.loads(result.stdout)
        refresh(ROOT, graph)
    validate(ROOT, json.loads((ROOT / DATA / "licenses_frontend.json").read_text()))
    print(
        "Bundled frontend license versions match the pinned dependencies; upstream notices preserved."
    )


if __name__ == "__main__":
    main()
