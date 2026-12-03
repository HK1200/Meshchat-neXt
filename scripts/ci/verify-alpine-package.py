#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Install a Linux APK using pinned Alpine inputs without a registry image pull."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import tempfile
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROOTFS_NAME = "alpine-minirootfs-3.20.10-x86_64.tar.gz"
ROOTFS_URL = (
    f"https://dl-cdn.alpinelinux.org/alpine/v3.20/releases/x86_64/{ROOTFS_NAME}"
)
# Published alongside the official rootfs; keep this pin with the version above.
ROOTFS_SHA256 = "0d44a414245f043ae56872a23762e6c9bee585da2cbe4aa81cbd0331eaf53223"
MAX_ROOTFS_BYTES = 16 * 1024 * 1024


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified_rootfs(cache: Path) -> Path:
    if cache.is_symlink() or not cache.resolve().is_relative_to(ROOT):
        raise ValueError("Alpine build inputs must remain in this checkout")
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / ROOTFS_NAME
    if target.is_symlink():
        raise ValueError("Refusing a symlinked Alpine input")
    if not target.exists():
        temporary: Path | None = None
        try:
            with (
                urllib.request.urlopen(ROOTFS_URL, timeout=45) as response,  # noqa: S310 - fixed HTTPS URL and pinned SHA256
                tempfile.NamedTemporaryFile(dir=cache, delete=False) as output,
            ):
                temporary = Path(output.name)
                if response.geturl() != ROOTFS_URL:
                    raise ValueError(
                        "The pinned Alpine download redirected unexpectedly"
                    )
                size = 0
                while block := response.read(1024 * 1024):
                    size += len(block)
                    if size > MAX_ROOTFS_BYTES:
                        raise ValueError("Oversized Alpine build input")
                    output.write(block)
            if digest(temporary) != ROOTFS_SHA256:
                raise ValueError("Alpine rootfs checksum mismatch")
            temporary.replace(target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    if not target.is_file() or target.stat().st_size > MAX_ROOTFS_BYTES:
        raise ValueError("Invalid Alpine build input")
    if digest(target) != ROOTFS_SHA256:
        raise ValueError("Alpine rootfs checksum mismatch")
    return target


def check_package(package: Path, container: str) -> None:
    if container not in {"docker", "podman"}:
        raise ValueError("Choose docker or podman")
    if package.is_symlink() or not package.is_file() or package.suffix != ".apk":
        raise ValueError("Choose a regular Linux .apk package")
    package = package.resolve(strict=True)
    work = ROOT / "temp-tests/alpine-package-check"
    if work.is_symlink():
        raise ValueError("Refusing a symlinked verification directory")
    archive = verified_rootfs(work / "inputs")
    identifier = uuid.uuid4().hex
    image = "meshchatnext-alpine-check:" + identifier
    instance = "meshchatnext-alpine-check-" + identifier
    with tempfile.TemporaryDirectory(prefix="install-", dir=work) as folder:
        context = Path(folder)
        if "," in str(context):
            raise ValueError(
                "The container verification directory cannot contain commas"
            )
        # The context contains only immutable upstream input and our candidate.
        shutil.copyfile(archive, context / "rootfs.tar.gz")
        try:
            os.link(package, context / "package.apk")
        except OSError:
            shutil.copyfile(package, context / "package.apk")
        (context / "Dockerfile").write_text(
            "FROM scratch\nADD rootfs.tar.gz /\n", encoding="utf-8"
        )
        (context / ".dockerignore").write_text(
            "*\n!Dockerfile\n!rootfs.tar.gz\n", encoding="utf-8"
        )
        built = False
        try:
            subprocess.run(
                [container, "build", "--network=none", "--tag", image, str(context)],
                check=True,
                timeout=180,
            )
            built = True
            # Keep the real install and dependency resolution gate. Only the
            # source of the test image changes; the application is not launched.
            subprocess.run(
                [
                    container,
                    "run",
                    "--rm",
                    "--pull=never",
                    "--name",
                    instance,
                    "--mount",
                    f"type=bind,source={context},target=/p,readonly",
                    image,
                    "apk",
                    "add",
                    "--allow-untrusted",
                    "--no-cache",
                    "/p/package.apk",
                ],
                check=True,
                timeout=600,
            )
        finally:
            if built:
                # A timeout can leave the named test container alive. Touch
                # only this invocation's random names, never global prune.
                subprocess.run(
                    [container, "rm", "--force", instance],
                    check=False,
                    timeout=30,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                subprocess.run(
                    [container, "image", "rm", "--force", image],
                    check=True,
                    timeout=30,
                )
    print("PASS: Linux APK installed using the checksum-pinned Alpine 3.20 rootfs")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", choices=("docker", "podman"), required=True)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    check_package(args.package, args.container)


if __name__ == "__main__":
    main()
