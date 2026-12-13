#!/usr/bin/env bash
# SPDX-License-Identifier: 0BSD
# Keep each synthetic WebView fixture in its own instrumentation process.
# Android force-stops the target when instrumentation finishes, so explicitly
# establish normal startup before every case and before background recovery.
set -euo pipefail

apk="${1:?usage: android-startup-navigation-tests.sh app.apk test.apk}"
test_apk="${2:?usage: android-startup-navigation-tests.sh app.apk test.apk}"
[[ -f "$apk" && -f "$test_apk" ]]
export ANDROID_SERIAL="${ANDROID_SERIAL:-$(adb get-serialno)}"
if [[ ! "$ANDROID_SERIAL" =~ ^emulator-[0-9]+$ ]] || [[ "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" != 1 ]]; then
    echo "Startup instrumentation requires a disposable emulator" >&2
    exit 1
fi
report_dir="${MESHCHATNEXT_STARTUP_TEST_REPORT_DIR:-temp-tests/android-startup-navigation}"
mkdir -p "$report_dir"
collect_failure() {
    adb logcat -d -t 2000 > "$report_dir/failure-logcat.txt" 2>&1 || true
    adb shell dumpsys activity activities > "$report_dir/failure-activities.txt" 2>&1 || true
    adb exec-out screencap -p > "$report_dir/failure-screen.png" 2>/dev/null || true
}
trap collect_failure ERR

adb install -r -t --no-incremental "$test_apk"
for method in legacyRemoteRequiresExplicitMigration \
    nonApplicationDocumentKeepsTheStartupOverlay \
    lateConnectionErrorDoesNotBlankTheRenderedInterface \
    validAppShellCanFinishMountingWithoutBeingReloaded; do
    MESHCHATNEXT_SMOKE_TIMEOUT_SEC=180 bash scripts/ci/android-emulator-smoke.sh "$apk"
    output="$report_dir/$method.txt"
    timeout 240 adb shell am instrument -w -r \
        -e class "com.meshchatnext.StartupNavigationTest#$method" \
        com.haadkoe.meshchatnext.test/androidx.test.runner.AndroidJUnitRunner > "$output"
    cat "$output"
    grep -q 'OK (1 test)' "$output"
    if grep -qE 'FAILURES!!!|INSTRUMENTATION_FAILED|INSTRUMENTATION_STATUS_CODE: -3' "$output"; then
        echo "Startup test failed or was skipped: $method" >&2
        collect_failure
        exit 1
    fi
done
# Finishing instrumentation terminates the target even when every case passes.
# The following recovery fixture must start from a real, healthy application.
MESHCHATNEXT_SMOKE_TIMEOUT_SEC=180 bash scripts/ci/android-emulator-smoke.sh "$apk"
