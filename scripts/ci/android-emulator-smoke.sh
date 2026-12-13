#!/usr/bin/env bash
# Install a Meshchat neXt APK on a disposable emulator, launch MainActivity,
# and fail if the Chaquopy backend does not become healthy.
#
# Expects: adb on PATH, one emulator online, APK path as $1 or MESHCHATNEXT_APK.
set -euo pipefail

PACKAGE="${MESHCHATNEXT_ANDROID_PACKAGE:-com.haadkoe.meshchatnext}"
ACTIVITY="${MESHCHATNEXT_ANDROID_ACTIVITY:-${PACKAGE}/com.meshchatnext.MainActivity}"
STATUS_PATH="/api/v1/status"
TIMEOUT_SEC="${MESHCHATNEXT_SMOKE_TIMEOUT_SEC:-180}"
LOGCAT_TAG_FILTER="${MESHCHATNEXT_SMOKE_LOGCAT_FILTER:-Python|meshchat|MeshChat|chaquo|AndroidRuntime}"
DEVICE_HTTP_PORT="${MESHCHATNEXT_SMOKE_DEVICE_PORT:-8012}"
FORWARD_LOCAL_PORT="${MESHCHATNEXT_SMOKE_FORWARD_PORT:-18080}"
PROBE_MAX_TIME="${MESHCHATNEXT_SMOKE_PROBE_MAX_TIME:-5}"
last_probe_body=""

APK="${1:-${MESHCHATNEXT_APK:-}}"
if [[ -z "${APK}" ]]; then
    echo "usage: $0 <path-to.apk>" >&2
    exit 2
fi
if [[ ! -f "${APK}" ]]; then
    echo "APK not found: ${APK}" >&2
    exit 2
fi

if ! command -v adb >/dev/null 2>&1; then
    echo "adb not found on PATH" >&2
    exit 2
fi

export ANDROID_SERIAL="${ANDROID_SERIAL:-$(adb get-serialno)}"
if [[ ! "$ANDROID_SERIAL" =~ ^emulator-[0-9]+$ ]] ||
    [[ "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" != 1 ]]; then
    echo "Only an explicitly selected emulator is permitted" >&2
    exit 2
fi
adb wait-for-device
deadline=$((SECONDS + 120))
until adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' | grep -qx '1'; do
    if (( SECONDS >= deadline )); then
        echo "emulator did not finish booting within 120s" >&2
        exit 1
    fi
    sleep 2
done

echo "Installing ${APK}"
adb install -r -t --no-incremental "${APK}"

echo "Clearing logcat and launching ${ACTIVITY}"
adb logcat -c || true
adb shell am force-stop "${PACKAGE}" || true
adb shell am start -W -n "${ACTIVITY}"

workdir="$(mktemp -d "${TMPDIR:-/tmp}/meshchatnext-android-smoke.XXXXXX")"
trap 'rm -rf "${workdir}"' EXIT
logcat_file="${workdir}/logcat.txt"
adb logcat -v time >"${logcat_file}" &
logcat_pid=$!
cleanup_logcat() {
    kill "${logcat_pid}" >/dev/null 2>&1 || true
    wait "${logcat_pid}" >/dev/null 2>&1 || true
}

teardown_adb_forward() {
    adb forward --remove "tcp:${FORWARD_LOCAL_PORT}" >/dev/null 2>&1 || true
}

setup_adb_forward() {
    adb forward --no-rebind "tcp:${FORWARD_LOCAL_PORT}" "tcp:${DEVICE_HTTP_PORT}"
}

trap 'cleanup_logcat; rm -rf "${workdir}"' EXIT

fail_with_logs() {
    local reason="$1"
    echo "::error::Android emulator smoke failed: ${reason}"
    if [[ -n "${last_probe_body}" ]]; then
        echo "---- last probe result ----"
        printf '%s\n' "${last_probe_body}"
    fi
    echo "---- logcat (filtered) ----"
    grep -E "${LOGCAT_TAG_FILTER}|PyException|SystemExit|ModuleNotFoundError|StorageLock|backend failed|Error starting Meshchat neXt" \
        "${logcat_file}" | tail -n 200 || true
    echo "---- logcat (tail) ----"
    tail -n 120 "${logcat_file}" || true
    exit 1
}

probe_status_ok() {
    last_probe_body="$(python3 "$(dirname "$0")/../android/emulator_backend.py" \
        --serial "$ANDROID_SERIAL" --package "$PACKAGE" --port "$FORWARD_LOCAL_PORT" \
        --timeout "$PROBE_MAX_TIME")"
}

setup_adb_forward
trap 'teardown_adb_forward; cleanup_logcat; rm -rf "${workdir}"' EXIT

echo "Waiting up to ${TIMEOUT_SEC}s for backend health (${STATUS_PATH})"
deadline=$((SECONDS + TIMEOUT_SEC))
healthy=0
while (( SECONDS < deadline )); do
    if grep -Eiq 'PyException|ModuleNotFoundError: No module named|SystemExit: 1|Meshchat neXt backend failed|Error starting Meshchat neXt server' \
        "${logcat_file}"; then
        fail_with_logs "fatal backend error seen in logcat"
    fi

    if probe_status_ok; then
        healthy=1
        break
    fi

    sleep 3
done

if [[ "${healthy}" -ne 1 ]]; then
    fail_with_logs "backend ${STATUS_PATH} did not return ok or starting within ${TIMEOUT_SEC}s"
fi

echo "Android emulator smoke OK: ${STATUS_PATH} -> ${last_probe_body}"
grep -E "${LOGCAT_TAG_FILTER}" "${logcat_file}" | tail -n 40 || true
