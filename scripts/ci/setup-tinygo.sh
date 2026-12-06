#!/bin/sh
# SPDX-License-Identifier: 0BSD
# Install only a checksum-pinned TinyGo release before using it for WASM builds.
# Usage: sh scripts/ci/setup-tinygo.sh 0.42.0
# Optional TINYGO_INSTALL_ROOT is the parent of the installed tinygo directory.
set -eu

# shellcheck source=priv.sh disable=SC1091
. "$(dirname "$0")/priv.sh"

VERSION="${1:?tinygo version required}"
ARCH="$(uname -m)"
if command -v tinygo >/dev/null 2>&1 && tinygo version | grep -Fq "tinygo version ${VERSION} "; then
    echo "tinygo ${VERSION} already installed"
    exit 0
fi

# Digests are the reviewed assets from the official v0.42.0 GitHub release.
# Add verified digests when changing a downloadable version.
case "${VERSION}:${ARCH}" in
    0.42.0:x86_64)
        RELEASE_ARCH=amd64
        EXPECTED=b87688fa2e19cee7d813cad7fd7dadb71dff3198e47125aba66ba4af5e490438
        ;;
    0.42.0:aarch64|0.42.0:arm64)
        RELEASE_ARCH=arm64
        EXPECTED=f2f3f863e63728b87772e7306bd6030df6e6c89773a7082eb0122113cf9e453d
        ;;
    *)
        echo "No reviewed TinyGo checksum for ${VERSION} on ${ARCH}." >&2
        exit 1
        ;;
esac

TARBALL="tinygo${VERSION}.linux-${RELEASE_ARCH}.tar.gz"
URL="https://github.com/tinygo-org/tinygo/releases/download/v${VERSION}/${TARBALL}"
TEMP_TINYGO="$(mktemp -d)"
trap 'rm -rf -- "${TEMP_TINYGO}"' EXIT HUP INT TERM
curl -fsSL --retry 3 --retry-all-errors --connect-timeout 20 --max-time 180 \
    -o "${TEMP_TINYGO}/${TARBALL}" "${URL}"
printf '%s  %s\n' "${EXPECTED}" "${TEMP_TINYGO}/${TARBALL}" | sha256sum -c -

INSTALL_ROOT="${TINYGO_INSTALL_ROOT:-/usr/local}"
if [ -w "${INSTALL_ROOT}" ]; then
    tar -C "${INSTALL_ROOT}" -xzf "${TEMP_TINYGO}/${TARBALL}"
else
    run_priv mkdir -p "${INSTALL_ROOT}"
    run_priv tar -C "${INSTALL_ROOT}" -xzf "${TEMP_TINYGO}/${TARBALL}"
fi
if [ -n "${GITHUB_PATH:-}" ]; then
    printf '%s\n' "${INSTALL_ROOT}/tinygo/bin" >> "${GITHUB_PATH}"
fi
"${INSTALL_ROOT}/tinygo/bin/tinygo" version
