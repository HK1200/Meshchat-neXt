# Meshchat neXt changelog

## 0.1.46

- Transfer files in multiple segments between approved File Sync peers. Check the requested file and its contents before replacing the local copy.
- Keep delivery options open when you hold Send on Android. A regular tap still sends the message.
- Fix an Android startup failure that could persist across restarts on some devices. Existing sign-in settings stay in place.
- Include the sign-in, startup recovery and background reply fixes from the unpublished 0.1.45 candidate.

The iOS preview has not been tested on a physical iPhone. Calls and message delivery while the app is fully suspended remain unverified.

## 0.1.45 (unpublished candidate)

- Keep sign-in enabled across desktop restarts. Verify the local service before opening a saved identity.
- Preserve a damaged Reticulum configuration and start offline so you can repair it without losing your settings.
- On Android, review the HTTPS address for a saved remote connection before reconnecting. The app keeps your old entry available for review.
- Keep Android reply alerts visible when the conversation is open in the background. Clear the alert when you return to the conversation.
- Keep terminal controls within reach on narrow screens and update the setup and recovery guides in the app.

The iOS preview has not been tested on a physical iPhone. Calls and message delivery while the app is fully suspended remain unverified.

## 0.1.44

- Wait for Relay Chat room rejoining to finish before posting, even when the TCP link is already connected. This prevents a post from getting ahead of room membership and missing the participants’ reply. Keep bounded reconnect waits, cancellation, rate limits and uncertain-send handling.
- Include the Android foreground-service handoff, startup, scheduled announces, DOMPurify 3.5.0 and Vue I18n 11.4.25 repairs from the unpublished candidates. Android, Windows, macOS and Linux share version 0.1.44 with the existing signing and updater identities.

## 0.1.43 (unpublished candidate)

- Start Android’s connection service while the app is visible and keep it running when the screen turns off or Android recreates the screen. This prevents the background-start exception that could terminate the Play build when leaving the app.
- Keep explicit Exit and restart controls effective, and retry a deferred service start when the app next becomes visible.
- Exercise the real screen-off handoff on Android 16 with the Play target SDK before granting any optional battery exemption.
- Include the Relay Chat reconnect, Android startup and scheduled-announce repairs, DOMPurify 3.5.0 and Vue I18n 11.4.25 from the unpublished candidates. Android, Windows, macOS and Linux share version 0.1.43 and keep their existing signing and updater identities.

## 0.1.42 (unpublished candidate)

- Keep a Relay Chat post in progress for up to 30 seconds when an existing room connection briefly drops. Wait for the room to rejoin before retrying a post rejected before transmission, and cancel the wait if the room or service is stopped. Commands, rate limits and uncertain sends retain their existing handling.
- Ignore packets from retired room links so an old session cannot mark its replacement as connected.
- Include the Android startup and listener-recovery repairs, DOMPurify 3.5.0, Vue I18n 11.4.25 and the frozen Android dependency inventory. Android, Windows, macOS and Linux share version 0.1.42 and retain their existing signing and updater identities.

## 0.1.41 (unpublished candidate)

- Retry temporarily occupied Reticulum listener ports before startup recovery changes a saved interface. Preserve the existing bounded recovery and warning for persistent failures.
- Include the patched Vue I18n, packaging dependencies and Android notice-inventory repair from the unpublished 0.1.39/0.1.40 candidates. Keep DOMPurify at 3.5.0 and all upstream notices intact.
- Keep matching Android, Windows, macOS and Linux versions, the existing signing and updater identities, and saved conversations and settings.

## 0.1.40 (unpublished candidate)

- Include the patched Vue I18n and packaging dependencies from the unpublished 0.1.39 candidate, with DOMPurify retained at 3.5.0.
- Refresh Android’s bundled frontend dependency inventory from the frozen lockfile before packaging. Reject stale critical library versions in direct Gradle builds and keep all upstream and native notices intact.
- Keep matching Android, Windows, macOS and Linux versions, existing signing and updater identities, and saved settings.

## 0.1.39 (unpublished candidate)

- Update Vue I18n to 11.4.25, including its shared compiler/runtime packages, for GHSA-9qc3-h48f-7h96 and GHSA-786j-gfwp-vhm5. Keep DOMPurify pinned to 3.5.0.
- Update the packaging tools to patched cross-spawn, Asar, glob, minimatch and filelock versions while retaining dependency integrity and release-age checks.
- Include the Android startup and Relay Chat notification repairs from 0.1.38, and verify that release staging selects only the final signed installer files.
- Keep matching Android, Windows, macOS and Linux versions, existing signing and updater identities, and saved settings.

## 0.1.38

- Keep an already rendered Android interface intact when a delayed startup retry reports a connection error. Verify the real WebView regression on the emulator.
- Fix cold Android startup by waiting for the actual app interface to mount, retrying browser error documents and allowing a slow first load to finish without repeated reloads.
- Serve frontend and documentation files without the failing SSL sendfile fallback, preserving range requests, compressed files, caching and path restrictions.

- Upgrade and pin DOMPurify to 3.5.0, including transitive resolutions, for GHSA-qm7q-q8h9-jg8q and GHSA-hrxw-jjj6-2g2j. Existing renderers do not enable the affected SAFE_FOR_TEMPLATES option.

- Show Android notifications for live Relay Chat mentions and open the matching hub and room when selected. Keep ordinary room posts quiet and respect Do Not Disturb and the currently open room.
- Prevent duplicate mention alerts when the same live event passes through the main loop twice, and preserve nicknames containing spaces.
- Explain static-only page hosting on devices that report that capability, while keeping executable pages available on desktop neXt.
- Keep matching Android, Windows, macOS and Linux versions and the existing signing and updater identities.

## 0.1.34

- Include the Relay Chat reconnect and Nomad parser repairs from the unpublished 0.1.33 candidate.
- Verify the Alpine Linux package using a checksum-pinned official root filesystem, retaining the actual package install gate while avoiding a separate Docker Hub image download.
- Explain the existing Android background battery permission and verify process recovery with that permission granted on the disposable test emulator, restoring its original policy afterward.
- Keep Android 11 and Android 16 smoke runs independent so one cannot cancel the other.
- Keep matching Android, Windows, macOS and Linux versions, the existing Android signing key and the signed updater identity.

## 0.1.33 (unpublished candidate)

- Preserve Relay Chat handshakes when late callbacks arrive from a retired connection, and avoid opening links over retired interface paths. This brings neXt into line with Family’s existing connection handling.
- Keep Nomad heading anchors compatible while avoiding the suffix expression reported by CodeQL, and verify installed parser bytes before bundling a release.
- Keep the same release version across Android, Windows, macOS and Linux packages.

## 0.1.32

- Restore the Android messaging backend when Android recreates the background connection service after process death. Recovery reuses the existing local profile and identity, respects remote-backend mode and pending storage migrations, and keeps the current screen's radio bridges intact.
- Exercise actual background process death in emulator CI, requiring both the backend and service to return without reopening the app.

- Keep the same release version across Android, Windows, macOS and Linux packages.

## 0.1.31

- Update frontend and desktop packaging dependencies with security repairs, including the patched tar 8 archive library and its tested native-build adapter.
- Verify signed Linux candidates before publication and wait for their isolated desktop processes to stop during testing, retaining Chromium sandboxing.
- Run nested package-manager commands directly so Windows, macOS and Linux builds use the installed tool consistently.
- Add numeric microphone-input and processing timings to call diagnostics without recording audio or retaining message content.
- Keep one version across Android, Windows, macOS and Linux packages and preserve the existing signing identities.

## 0.1.29

- Show the negotiated Reticulum call quality for every Opus and Codec2 profile. Previously, Codec2 could show no quality, while Opus exposed its internal preset number instead of the call's quality setting.
- Preserve settings and Reticulum identities during in-place upgrades, with matching versions across Android, Windows, macOS and Linux packages.

## 0.1.28

- Import files for RNCP transfers through the Android and browser file pickers, with streamed uploads and validated import responses.
- Make Nomad page and download links accessible through their actionable controls.
- Add explicit per-recipient routes for compatible incoming-call alert providers. Signed hints and cancellation are bound to the selected contact and sent over verified HTTPS; removing a route stops future hints. This does not make a suspended iOS app reachable without a push-capable signed build and configured provider.
- Preserve settings and Reticulum identities during in-place upgrades, with matching versions across Android, Windows, macOS and Linux packages.

## 0.1.27

- Wait for all RNCP file segments before reporting completion and closing the link, fixing incomplete transfers larger than about 1 MiB.
- Preserve cancellation, later-segment failures and final progress throughout the transfer.
- Keep matching versions across Android, Windows, macOS and Linux packages.

## 0.1.26

- Keep healthy RNCP file sends and fetches running beyond two minutes on slow connections.
- Retain the remote-resource start deadline and Reticulum’s own stalled-transfer watchdog.
- Keep matching versions across Android, Windows, macOS and Linux packages.

## 0.1.25

- Transfer discovered-interface credentials and coordinates through a one-use in-memory draft, preserving the add-interface form without storing those details in browser session storage.
- Reserve legacy Android download filenames atomically, preserve existing files after repeated collisions, and reject paths outside the download directory.
- Correct Micron link filtering so ordinary relative links work and unapproved hyphenated URL schemes are removed.
- Link directly to the project's enabled private vulnerability-reporting channel.
- Keep matching versions across Android, Windows, macOS and Linux packages.

## 0.1.23

- Resume a retained Reticulum direct message when its old connection has closed and a fresh active link is available.
- Preserve the original signed packet, delivery attempts and deadlines; completed, cancelled and live location messages are not restarted.
- Keep one release version across Android, Windows, macOS and Linux packages.
- Allow the official Ubuntu ARM64 package mirror in the release build and resolve annotated tags correctly when resuming a draft.

## 0.1.21

- Make Wi-Fi hardware optional on Android so cellular-only devices are not excluded. Reticulum, MeshCore and SIP networking permissions are retained.
- Keep the same release version across all supported desktop and Android packages.
- Update build and Android test tools to address published dependency advisories, retaining upstream notices.
- Keep verified Python build inputs available after temporary CI artifacts expire.
- Preserve qualified 16 KB-compatible Android native libraries and reject incompatible or desktop libraries in release packaging.

## 0.1.20

- Restore scheduled Reticulum text and voice announces on Android by preserving background-broadcast options in the notification bridge.
- Fix Android SIP Opus audio by matching the native audio adapter’s mono PCM format while retaining standard Opus RTP signaling.
- Keep Speaker and Mute available when answering SIP calls on a locked phone, and open the normal SIP dialer after unlocking.
- Test the actual packaged SIP codec on the Android emulator.
- Publish all supported desktop and Android packages with the same version number.

## 0.1.19

- Android uses one ongoing notification for background operation, SIP status, and MeshCore location sharing. Stop sharing is available from that notification.
- Android builds can provision Codec2 from a shared dependency directory linked into the checkout.

## 0.1.18

- Prefer RMAP 4343 and include RMAP 4242, WashMesh, and Chicagoland Mesh in the default Internet TCP setup.
- Add missing default peers from RNS Interfaces while preserving saved peer settings.

## 0.1.17

- Add RMAP, WashMesh, and Chicagoland Mesh when a new Reticulum setup uses the default TCP peer.

## 0.1.16

- Use device time for MeshCore room posts when the companion clock is far ahead or unreadable.

## 0.1.15

- Guide Android users through device permissions at first launch and from Settings → App features.
- Explain the notification and full-screen alert permissions used for incoming calls on a locked phone.

## 0.1.14 (Android)

- Give Reticulum and MeshCore direct messages a separate Android alert channel, privacy options and a test button.
- Check the Android stable update feed independently of desktop releases.

## 0.1.13 (Android)

- Share one Android background connection card when SIP and mesh are both active. Incoming call controls remain available.

## 0.1.12

- Refresh active call state each second so a missed live hang-up event does not leave the call screen connected for the idle polling interval.
- Add a visible Android speaker routing control to both Reticulum call views.
- Restore the configured microphone speech filters for Android and browser Reticulum calls, including automatic level control. Correct legacy LXST amplitude gain conversion.
- Direct Android volume buttons to call volume during calls.

## 0.1.11

- MeshCore rooms use saved passwords to sign in in the background when the companion connects. Leaving the room screen keeps the session.
- Correct an ahead-of-phone companion clock before submitting a room post. Distinguish a future saved send timestamp from the companion clock, and keep uncertain send attempts from being retried as new posts.
- Include the checksum-pinned Android Codec2 rebuild tool used to repair the low-bandwidth audio module.

## 0.1.10

- Correct Reticulum call playback pitch and timing and match the negotiated microphone framing when the call profile changes.
- Group Android communication notifications while keeping incoming call answer and decline controls accessible.
- Refresh a peer’s advertised name in conversations without changing a locally saved nickname.
- Show the last location update on selected map pins.

## 0.1.9

- Conversations separates MeshCore and Reticulum threads and makes the network clear when starting a chat. Contact pickers can add a discovered contact after you choose the correct identity.
- Long MeshCore texts split into smaller radio messages. neXt waits for confirmation before sending the next part and keeps unsent text in the draft. Private messages start with flood routing unless a direct route was learned recently, and a direct send without an acknowledgment can fall back to flood once.
- Saved MeshCore repeaters try their stored administrator password first. Repeater administration has grouped access controls, a route check without a password, immediate read actions, and a control for repeating. Admin requests use the companion’s round-trip estimate. An unconfirmed command leaves the session open and later replies are labeled unverified when they could be delayed.
- Share private locations with approved contacts once or for a set duration while neXt is in the foreground. Timed sharing continues when you leave the conversation and updates less often while stationary. Open a received location from the chat or the map. Private telemetry stays out of chat history and message notifications.
- Relay Chat opens its hub and room list from the sidebar. Back from a room returns to the list.
- More groups RNS Interfaces, Tools and Settings. The app labels RNS Identities and RNS Phonebook explicitly. Telephone puts Contacts ahead of the RNS Phonebook and separates its MeshCore, Reticulum and SIP/HOIP sections.

## 0.1.8

- Keep MeshCore room and repeater tabs selected during background refreshes.
- Opt in to signing back into an open room once per radio connection using its securely saved member password.
- Start a MeshCore chat from the searchable contact picker in the phone’s Conversations plus menu or desktop sidebar.
- Share a room server’s name and public key from its node page.

## 0.1.7

- Exchange Family-compatible private MeshCore locations with separately approved saved contacts. Share the device location once through an encrypted direct message, with explicit consent per companion and contact, stale/replay protection, prefix-collision rejection and private map labels. Received location frames do not create chat bubbles or notifications.

- Use source-pinned desktop Python runtimes with Expat 2.10.0 security fixes, including the official CPython backport on Windows, and check the actual parser in frozen builds.

- Build Android’s XML parser against Expat 2.10.0 security fixes, preserving the vendor Python kernel and all other target archive files.

- Reply to MeshCore room posts with a short public quote and author hint, counting the complete reply against the existing 160-byte limit. Reply context and drafts are cleared when changing identity or radio.
- Keep room drafts editable after a confirmed pre-send validation or clock failure. Restore the composer when the exact previous submission receives a definite stored outcome, without automatically transmitting it again.

- Initialize frozen desktop worker support before application imports, preventing propagation-stamp workers from failing during RNS startup. Packaged runtime checks now execute a real synthetic LXMF validation task.

- Prevent desktop startup and tests from terminating another running profile. Linux orphan cleanup requires verified same-user, executable and profile ownership; automatic cleanup stays disabled where ownership cannot be proven.

- Simplify MeshCore repeater and room-server pages with task tabs, grouped administrator actions and collapsed identity details. Room messages open first, and drafts survive tab changes.
- Show saved MeshCore contact names for unique room-author prefix matches, retaining the unverified prefix and avoiding ambiguous matches.
- Apply the shared blocked-phrase and regex rules to incoming MeshCore direct messages, channel posts and room posts before history, unread counts or notifications. Room and channel author hints do not grant contact status, and matching posts never automatically ban a room server.
- Preserve repeater terminal, MediaMesh / Radio2, multi-radio routing and existing Reticulum automatic banishment.

## 0.1.6

- Update Android certificate trust bundles and the packaged Python runtime to address the compromised eMudhra certificate authorities.

- Add an administrator repeater terminal and firmware-aware MediaMesh / Radio2 controls, with explicit command confirmation, profile readback and protection against stale responses after changing radios.

- Expand individual MeshCore message-path candidates to inspect their public key, type and reported position, with a map link when coordinates are available. Partial route maps retain gaps for unknown or ambiguous hops.
- Search saved MeshCore node names and public-key prefixes locally, independently of geographic place search, including while offline.
- Store multiple labelled Home, Office, Mobile or Other SIP destinations per contact. Add an extension from Edit contact to the shared Telephone SIP phonebook without losing existing numbers.
- Move SIP and MeshCore link management into the main contact editor. Put Add contact in the header on phones and make long SIP lists scroll with clear counts and search reset controls.
- Renaming a contact updates only records belonging to the same identity, and stops further rename writes when the active identity changes.

## 0.1.5

- Fixed the mobile sidebar staying open when selecting its current destination, including after Back restores the drawer. Different destinations, sidebar reordering and onboarding Back retain their existing behavior.
- Windows 11 x64 portable and installer packages are published as unsigned binaries. Native default and forced AppContainer UI, static assets, cleanup, installer upgrade and profile preservation were verified. Signed update feeds verify package integrity; they do not provide Windows Authenticode signing. Android retains its permanent APK certificate.

## 0.1.4

- Update download and storage failures stay on the Updates page instead of being mistaken for an expired app login. Android update staging avoids unsupported file-metadata copies on shared storage. Failed partial downloads are removed.
- Updated translation HTML sanitization to address GHSA-83rm-6c8r-g728.

- MeshCore maps animate newly received flood packets as glowing comets with fading tails and node pulses. Unknown, ambiguous and unlocated hops break the animation; one compact expandable badge explains gaps without claiming a node location. Effects are scoped to the selected radio and respect reduced-motion settings.

- SIP registration tries other account-allowed connections after failure and retries unavailable connections periodically. A healthy registered connection stays selected.
- Phone sidebar destinations come into view automatically. More → Reorder sidebar provides Save/Cancel controls, and Android Back cancels reordering.
- Fixed Back during first-start setup.
- MeshCore Your channels includes per-channel All messages, Mentions only and Muted notification controls, with unread totals. These controls change alerts, not the messages displayed.
- Nearby discovery can display a repeater’s reported Radio2 profile in node, map and network details. Legacy replies remain Unknown; no response is not proof of absent support. Positive detection with compatible hardware remains unverified.
- Windows source support includes native SIP/audio, USB/Bluetooth transports and protected credential storage. Windows downloads remain withheld pending signing and final package verification.

## 0.1.3

- Compact expandable map credits and consistent Close/Android Back dismissal of MeshCore visualiser details.

- Switch Network visualiser between Reticulum and MeshCore, choose a companion, and inspect known nodes and latest stored outbound routes with explicit unknown/ambiguous hops.

- Tap MeshCore nodes, or long-press map nodes and position dots for read-only details, including Teams context and a choice between overlapping nodes. Desktop right-click also opens details; Back dismisses the popup.

- Connect multiple MeshCore companions, each with its own identity, receiving and automatic reconnect.
- Choose a combined inbox with radio labels or separate radio views, and select the sending radio in direct conversations.
- Manage each radio’s connection, identity, radio profiles and backups together in its own expandable card.
- Improved Bluetooth recovery after delayed channel replies and prevented repeated discovery during normal status refreshes.
- Linux packages include the Bluetooth D-Bus dependencies required by the frozen application.
- Release dependency inventories are included for scheduled security re-scanning.

## 0.1.2

- Verified Android updates open Android’s installer directly, with clear completion and cancellation feedback and a manual file fallback.
- Updates preserve the existing permission for lock-screen incoming calls.
- SIP incoming calls have a dedicated lock-screen Answer/Decline screen and repeating vibration that stops when answered or declined.
- Added outgoing SIP ringback and improved background SIP connection handling.

## 0.1.1

- Additional Android APKs for 32-bit ARM and x86_64, alongside ARM64.
- Improved landscape scrolling, compact message composers and navigation on phone screens.
- Photo and voice editors use scrollable dialogs so attachment controls cannot push Send off-screen.
- A visible Offline maps control and a verified, one-step regional map download with progress and cancellation.
- Fixed the changelog overlapping setup and the map search field overlapping controls on short screens.
- HOIP live phonebook access from SIP contacts, with clear internet and I2P browser requirements.
- Clear SIP availability on Android versions older than Android 9.

## 0.1.0 — Initial release

### Communications

- Reticulum LXMF messaging and LXST calls, with supported radio, LAN and internet interfaces.
- Independent MeshCore Bluetooth/USB companion connections alongside Reticulum/RNode.
- Clearly labelled conversations, shared contact management and explicit cross-network linking.
- Separate Reticulum and MeshCore announce lists, plus local/flood MeshCore adverts.
- MeshCore channels with unread navigation, ordering, hide/show, deletion, replies, notification modes and local message blocking.
- SIP extension calling with configurable accounts, an editable HOIP server preset, optional secure password storage and automatic reconnection.

### MeshCore radios and media

- Companion radio settings and supported 1–3 byte path hashes.
- Supported repeater, room-server and sensor discovery, login, status and administration.
- RX logs, trace tools, supported region discovery and channel scoping.
- DM acknowledgments, separate heard-repeat counts and captured-path details with location-aware map views.
- Optional MediaMesh/Radio2 photos and recorded voice clips in DMs and channels, with previews, downloads, retries and cached playback.
- Identity sharing, encrypted identity backups and supported official-client JSON configuration imports.

### Maps and tactical tools

- Online/offline maps and supported tile storage/import.
- Team positions, pins, reports, drawings, routes and optional alerts/geofence monitoring.
- Opt-in, time-limited background position sharing on supported Android devices.
- Supported TAK data packages and optional verified TLS TAK-server connections.

### Setup and usability

- First-start setup for selected services, existing identities/backups and optional client devices.
- Expandable help, a searchable interactive field guide and a GitHub-readable FAQ.
- Consistent network labels, compact phone chat controls and app-aware Android Back navigation, including returning to the mobile sidebar after selecting a destination.
- Meshchat neXt branding, N artwork, application namespace and separate app storage.

Radio2 media, node management and TAK compatibility depend on supported firmware and formats. See the [field guide](docs/guide/README.md) for requirements and privacy limitations. Production signing, repository/reporting URLs and release assets are configured before publication.

The firmware assistant is deferred. Prior source-project history is preserved in [SOURCE_HISTORY.md](SOURCE_HISTORY.md); those version numbers do not describe neXt releases.

### Updates

- Enabled automatic signed-update checks using the independent neXt release identity and GitHub feed. Downloads remain user initiated and Android installation requires approval.
