<p align="center">
  <img src="logo/logo.png" width="112" alt="Meshchat neXt" />
</p>

<h1 align="center">Meshchat neXt</h1>

<p align="center">Mesh messaging, tactical mapping and extension calling—together, with clear network boundaries.</p>

Meshchat neXt brings **Reticulum**, **MeshCore**, **tactical mapping** and **SIP calling** into one app. Start with the services you need, connect your devices, and keep conversations organized without losing track of which network you are using.

Use it over compatible LoRa radios, local networks or internet connections, depending on the service. Reticulum/RNode and MeshCore can run simultaneously through their own independent connections.

**New here?** Start with the [field guide](docs/guide/README.md). It explains the networks, device setup, everyday use and common questions without assuming prior experience.

Testing on Google Play? Follow the [closed-test setup guide](docs/CLOSED_TESTING.md) for the correct opt-in links and existing-install updates.

## Choose how you communicate

| Service            | What it does                                                                                                   | What you need                                                 |
| ------------------ | -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| **Reticulum**      | LXMF messaging, announces, contacts and LXST voice calls over supported interfaces                             | A suitable network connection; an RNode is optional           |
| **MeshCore**       | LoRa direct messages, hashtag/private channels, discovery and supported repeater, room-server and sensor tools | A compatible MeshCore companion connected by Bluetooth or USB |
| **Tactical tools** | Map positions, pins, reports, drawings, routes, team alerts and supported TAK data exchange                    | Maps and optional MeshCore team or TAK-server configuration   |
| **SIP**            | Internet extension calling, including an editable Hams Over IP server preset                                   | Your own provider account, extension and password             |

**One interface does not mean one network.** Reticulum, MeshCore and SIP retain separate identities, addresses and connections. Messages are not automatically bridged between them. Contacts are linked across services only when you explicitly choose to link them.

## Highlights

### Messaging and contacts

- Reticulum and MeshCore conversations in the same Messages area, with clear network labels.
- Shared contact management with separate addresses and explicit cross-network linking.
- Separate Reticulum and MeshCore announce lists.
- MeshCore channels with unread indicators, ordering, hide/show, deletion and replies.
- All-message, mentions-only and muted channel notifications, plus local message blocking.
- DM acknowledgments, heard-repeat counts and captured-path details where available.
- Map captured paths or reported client locations when usable location information exists.
- Explore Reticulum or MeshCore in Network visualiser, with per-radio known nodes and clearly labelled stored routes.
- Tap MeshCore nodes or long-press map dots for available node details, with Teams context and a choice between overlapping points.

### Radios and mesh tools

- Independent RNode and MeshCore connections. Multiple MeshCore companions retain their own identities, receiving and automatic reconnect.
- Choose a combined inbox with radio labels or separate radio views; select the sending radio for each direct conversation.
- MeshCore Bluetooth/USB selection and connection controls.
- Frequency, bandwidth, spreading factor, coding rate, transmit power and supported 1–3 byte path hashes.
- Local/flood adverts, node discovery, trace tools, RX logs, noise information and supported region discovery/channel scoping.
- Supported node login, status and administration, with optional secure credential saving on Android.

### Photos, voice and tactical mapping

- Optional MediaMesh/Radio2 photos and recorded voice clips in MeshCore DMs and channels.
- Preview before sending, explicit downloads/retries and cached viewing/playback.
- Offline maps with supported tile storage/import, plus tactical positions, reports, drawings and routes.
- Optional MeshCore packet comets and node pulses from observed traffic, with one expandable gap badge and compact map credits. Unknown hops remain disconnected.
- Optional team alerts, geofence monitoring and time-limited background position sharing.
- Supported TAK package import/export and optional TAK-server connections.

Radio2 media requires compatible firmware and client support at both ends. **Standard MeshCore text does not require Radio2.** Radio2 uses a second profile on the same transceiver; it does not provide live MeshCore telephone calls.

## Get started

1. Download the current version from [GitHub Releases](https://github.com/HK1200/Meshchat-neXt/releases/latest).
    - **Windows** · Choose the x64 installer or portable executable.
    - **macOS** · Choose the Apple silicon (ARM64) or Intel (x64) DMG.
    - **Linux** · Choose the package for your distribution and processor. On Linux Mint and Ubuntu, prefer the matching amd64 or arm64 `.deb`; portable AppImages are also provided. Ubuntu 26.04 AppImages require appropriate sandbox integration. See the [Linux installation and update guide](docs/en/platform-guides/linux-desktop.md).
    - **Android** · Choose the universal Android APK, which includes ARM64, ARMv7 and x86_64. neXt supports Android 7 and later. SIP calling requires Android 9 or later.
2. Choose the services you want during first-start setup. You can revisit these choices under **Settings → App features**.
3. Keep your existing setup or import a supported identity/backup. Review the proposed changes before applying them.
4. Connect your RNode and/or MeshCore companion, or configure the network interfaces you need. Choosing Reticulum internet TCP adds separate peers for **RMAP 4343 and 4242, WashMesh and Chicagoland Mesh**. You can edit, enable or disable them individually under **RNS Interfaces**.
5. For SIP, enter your own account details under **Settings → SIP**. The HOIP server preset is editable; no personal account is supplied.
6. Send a short test message or make an extension call to a known reachable contact.

Existing radio settings take priority over setup defaults. Use firmware for your exact board, radio module and Bluetooth/USB connection. Setup explains the optional Radio2 firmware requirements and links to the relevant releases.

### Bringing an existing setup?

Supported imports include Reticulum identity exports, recognized MeshCore companion JSON configurations, supported multi-device archives and encrypted neXt identity backups. The preview identifies supported fields and possible changes.

Import support varies by format. A backup cannot create Android Bluetooth pairing bonds, and an identity import does not automatically restore another app’s complete message database.

## Learn more

- [Complete field guide and FAQ](docs/guide/README.md)
- [Interactive field guide](docs/guide/index.html)—download/open the HTML edition for search and checklists; GitHub renders the Markdown edition above.
- [Linux installation, radios and updates](docs/en/platform-guides/linux-desktop.md)
- [Android build instructions](android/README.md)
- [Developer handbook](docs/en/getting-started.md)

## Compatibility and important limits

neXt uses each service’s supported protocols. Reticulum messaging depends on LXMF compatibility, and Reticulum calling requires LXST support. MeshCore text, Radio2 media and tactical messages each have their own firmware/client requirements. Supported neXt/Open TAK media and tactical exchanges have been tested; this does not imply support for every TAK datatype or deployment.

- **MediaMesh photo/audio payloads are unencrypted over radio**, even when the announcing DM is encrypted. Do not assume an encrypted DM protects its media transfer.
- Public hashtag channels are not private. Region scoping controls forwarding, not access or encryption.
- Heard repeats are observed matching packets, not a unique-repeater count or proof of delivery. Short path hashes can match more than one node.
- Offline maps require the relevant tiles to be stored on the device. Wi-Fi access alone does not make every map area available offline.
- SIP availability and audio depend on the provider and network. HOIP calls extensions rather than ordinary telephone numbers; its UDP preset does not promise end-to-end encrypted calling.
- Firmware determines available radio/node controls. USB reattachment can require refreshing and selecting the device again.

## Community and support

Join **Meshchat neXt Relay** over Reticulum:

**Destination:** `ef933cd2c155bbef703fdf59100598a8`

| Room                             | Use it for                         |
| -------------------------------- | ---------------------------------- |
| `bug reports`                    | Problems and reproducible failures |
| `feature requests & suggestions` | Ideas and improvements             |
| `general`                        | Questions and community discussion |

In the app, open **About → Contact / Support**. You can also use the [Meshchat neXt issue tracker](https://github.com/hk1200/Meshchat-neXt/issues) for bugs and feature requests.

**MeshCore local user chat:** Join `#meshchat_next` for support and chat amongst local users. This channel is **not monitored by the developer** and its reach depends on your local mesh. Use GitHub or Meshchat neXt Relay for developer reports and feature requests.

Include the app version, device/platform and steps to reproduce a problem. Remove passwords, private keys and other sensitive information before sharing diagnostics. Opening a relay room does not automatically submit a report.

## Open source and acknowledgments

Meshchat neXt brings together work from several open-source communities. Original authorship, copyright notices and dependency licenses are retained.

See [LICENSE](LICENSE), [licensing and acknowledgments](LEGAL.md), and the application’s third-party notices. The neXt N mark is available as an editable [SVG](logo/logo.svg).

### Verified updates

Use **Settings → Updates** to check for a new version. Android verifies the signed manifest and APK checksum before asking you to approve the install. Install updates over your existing app to retain your settings and identities.

If an older Android release says updates are disabled, install the matching APK from the [current release](https://github.com/HK1200/Meshchat-neXt/releases/latest) over the existing app. Keep the app installed and retain its data; you do not need to install the older v0.1.15 first.

On Android, you can reopen the first-run permission guide under **Settings → App features → Permission checkup**.
