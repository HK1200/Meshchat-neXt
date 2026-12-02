# neXt Android updates

Official GitHub builds use the Meshchat neXt repository and its pinned update
signer by default. The publisher is already configured; users do not need to set
environment variables. The updater checks the signed manifest and the APK's
checksum before offering installation. Android then verifies the existing app's
signing certificate and asks the user to confirm the in-place update.

Use the app's **Check for updates** action for GitHub APK installs. Keep the
existing app installed so its settings, messages and Reticulum identity remain
available. Google Play installs receive updates through their Play testing or
production track, using the Google account enrolled for that app.

For release maintainers, `MESHCHATNEXT_UPDATE_BASE_URL` and
`MESHCHATNEXT_UPDATE_SIGNER` are deliberate overrides for private builds. Official
releases retain the project defaults. The `next-release-check.yml` workflow and
`scripts/ci/verify-next-release.py` verify the expected publisher, manifests,
checksums and Android certificate before publication. Private signing keys stay
outside the source tree.

Android serves an already verified staged APK through `/api/v1/update/payload`
and rechecks its checksum before download. Updates require Android's installer
confirmation; they are not installed silently.

# Voicemail speech

Android generates greetings using an installed offline Android speech voice. `VoicemailTextToSpeech` runs initialization on the Android main thread and waits on a Python worker, with bounded waits and cleanup on every path. Speech text is never intentionally sent to a network voice. Voice/language uses an Android voice name or BCP 47 language code, such as `en-US`. Existing speed and pitch controls are mapped to Android rates; eSpeak word-gap controls remain desktop-only.

The status API exposes `has_tts` and `tts_provider`, retaining `has_espeak` for older clients. Recording and uploading greetings remain available without a speech engine. Failed generation or encoding preserves the existing greeting.

Android voicemail encoding also requires packaged libogg. Provision it with `python3 scripts/android/provision-ogg.py --abis arm64-v8a,x86_64,armeabi-v7a`. The source archive is pinned to the official Xiph SHA-256, and Gradle fails packaging when a selected ABI is missing the library. The Android PyOgg discovery hook loads it from the native library directory alongside libopus.

Greeting playback also requires libopusfile. After provisioning Opus and Ogg, run `python3 scripts/android/provision-opusfile.py --abis arm64-v8a,x86_64`. Its release source and dependency headers are checksum-pinned; only the local-file decoder is built, without the HTTP/URL backend. Gradle verifies the library for each selected ABI before packaging.
