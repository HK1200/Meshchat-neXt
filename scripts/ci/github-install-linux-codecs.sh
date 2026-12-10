#!/usr/bin/env bash
# Restore codec package availability only on an explicitly identified hosted
# Ubuntu runner. Keep apt authentication, existing sources and local hosts intact.
set -euo pipefail

# shellcheck source=priv.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/priv.sh"
CODEC_PACKAGES=(libopus0 libogg0 libcodec2-dev)
MESHCHATNEXT_CODEC_TMP=""

codec_recovery_source() { echo /etc/apt/sources.list.d/meshchatnext-ci-codecs.sources; }
codec_archive_keyring() { echo /usr/share/keyrings/ubuntu-archive-keyring.gpg; }

codec_packages_ready() {
    local package
    for package in "${CODEC_PACKAGES[@]}"; do
        if ! LC_ALL=C apt-cache "$@" policy "$package" | awk '
            /^[[:space:]]*Candidate:/ { if ($2 != "(none)") ready = 1 }
            END { exit !ready }
        '; then
            return 1
        fi
    done
}

codec_main() {
    local common=(-o Acquire::Retries=1 -o Acquire::http::Timeout=20
                  -o Acquire::https::Timeout=20 -o APT::Update::Error-Mode=any)
    if run_priv apt-get "${common[@]}" update -y && codec_packages_ready; then
        run_priv apt-get "${common[@]}" install -y --no-install-recommends "${CODEC_PACKAGES[@]}"
        return
    fi

    # runner.environment is passed by the composite action, rather than
    # assuming a local Ubuntu computer is an ephemeral GitHub runner.
    if [[ "${GITHUB_ACTIONS:-}" != true || "${MESHCHATNEXT_CI_HOSTED:-}" != true ]] ||
        ! command -v lsb_release >/dev/null 2>&1 || [[ "$(lsb_release -is)" != Ubuntu ]]; then
        echo "Codec package index is incomplete; automatic source repair is limited to GitHub-hosted Ubuntu." >&2
        return 1
    fi
    local suite arch archive security keyring destination
    suite="$(lsb_release -cs)"; arch="$(dpkg --print-architecture)"
    case "$suite" in jammy|noble|resolute) ;; *) echo "Unsupported Ubuntu suite for source repair" >&2; return 1 ;; esac
    case "$arch" in amd64|arm64) ;; *) echo "Unsupported Ubuntu architecture for source repair" >&2; return 1 ;; esac
    archive=https://archive.ubuntu.com/ubuntu
    security=https://security.ubuntu.com/ubuntu
    # 26.04 merges ARM64 into the main archive; 22.04/24.04 ARM64 use ports.
    if [[ "$arch" == arm64 && "$suite" != resolute ]]; then
        archive=https://ports.ubuntu.com/ubuntu-ports
        security="$archive"
    fi
    keyring="$(codec_archive_keyring)"; destination="$(codec_recovery_source)"
    if [[ ! -r "$keyring" || ! -s "$keyring" || -L "$destination" ]]; then
        echo "Required Ubuntu archive keyring or safe recovery path is unavailable." >&2
        return 1
    fi
    MESHCHATNEXT_CODEC_TMP="$(mktemp -d)"
    trap 'rm -rf -- "${MESHCHATNEXT_CODEC_TMP}"' EXIT
    cat > "${MESHCHATNEXT_CODEC_TMP}/ubuntu.sources" <<EOF
Types: deb
URIs: ${archive}
Suites: ${suite} ${suite}-updates ${suite}-backports
Components: main universe
Signed-By: ${keyring}

Types: deb
URIs: ${security}
Suites: ${suite}-security
Components: main universe
Signed-By: ${keyring}
EOF
    if [[ -e "$destination" ]]; then
        if ! cmp -s "${MESHCHATNEXT_CODEC_TMP}/ubuntu.sources" "$destination"; then
            echo "Existing recovery source differs; leaving it unchanged." >&2
            return 1
        fi
    else
        run_priv install -m 0644 "${MESHCHATNEXT_CODEC_TMP}/ubuntu.sources" "$destination"
    fi
    # Refresh only these authenticated official sources. Do not delete indexes
    # belonging to the runner's existing repositories or relax apt signatures.
    local sources=(-o "Dir::Etc::sourcelist=${destination}" -o Dir::Etc::sourceparts=-
                   -o APT::Get::List-Cleanup=0)
    echo "Refreshing official signed Ubuntu codec indexes on the hosted runner."
    run_priv apt-get "${common[@]}" "${sources[@]}" update -y
    if ! codec_packages_ready "${sources[@]}"; then
        echo "Official Ubuntu indexes still lack the required codecs." >&2
        return 1
    fi
    run_priv apt-get "${common[@]}" "${sources[@]}" install -y --no-install-recommends "${CODEC_PACKAGES[@]}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    codec_main
fi
