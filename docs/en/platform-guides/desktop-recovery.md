# Desktop setup, backups and recovery

Use a package from the [current HK1200 release](https://github.com/HK1200/Meshchat-neXt/releases/latest)
that matches your operating system and processor. The [installation guide](../installation.md)
covers Windows and macOS; [Linux setup](linux-desktop.md) explains packages,
radio access and Ubuntu sandbox requirements. Keep the checksum file from the
same release.

## Keep the profile when updating

Close neXt before replacing its application files. Install over the existing
copy, then reopen it with the same data-folder arguments or shortcut. Check your
identity, a recent conversation and the saved interfaces afterward. Do not
uninstall, clear the profile or create a replacement identity to force an update.

An installed desktop copy normally uses `.meshchat-next` and `.reticulum` under
your user home directory. Windows portable copies normally use those two folders
beside the portable executable. A configured `--data-dir` instead contains
`storage` and `.reticulum`; explicit storage/config overrides take precedence.
Hidden folders may need to be enabled in the file manager. Preserve the actual
folders your installation uses, including its downloaded files and maps.

After quitting neXt, make a private copy of both folders before a development
upgrade, moving computers or changing package types. Do not merge two live
profiles or run two copies against the same folders. A Reticulum identity is a
private key: a contact QR contains public addresses and cannot replace its backup.
Passwords held in the operating system's secure store may need entering again
on another computer. Keep backups outside the application installation folder.

## If startup stops or shows an older page

1. Close the failed window and any previous neXt copy, then reopen the installed
   app from its normal shortcut. Do not remove its data folders.
2. Check free disk space and that the configured profile and Reticulum folders
   are still mounted and writable by your user. A missing external drive can
   prevent the original profile from loading.
3. Read the startup error. If Reticulum is still starting, wait for its actual
   status before adding interfaces again. An interface list that has not loaded
   is not proof that saved interfaces were deleted.
4. On Linux, distinguish an AppImage mount failure from Ubuntu's sandbox policy.
   Use the [documented package or scoped setup](linux-desktop.md); keep Chromium
   sandboxing enabled. On Windows/macOS, leave operating-system protections on.
5. If the error remains, retain the version, package filename, error text and
   relevant log. Review logs for private information before sharing them. Keep
   credentials, private identity files and full profile backups out of public
   issues.

## If your interfaces disappear after a configuration error

In builds with offline recovery, neXt saves a damaged Reticulum file as
`config.corrupt.*` beside `config` and starts with no interfaces or shared
instance. If it cannot save the original, recovery stops. Keep the saved
file private. It may contain connection details and keys.

Close neXt, back up both folders, and restore a known working `config`
or correct a copy of the saved file. Check the enabled interfaces before
restarting. Older builds may turn on default LAN discovery during repair.

## If Reticulum fails before you can sign in

If you rely on `--auth` or `MESHCHAT_AUTH=true`, include it on every launch.
Keep the server on loopback and confirm that a new private browser window
requires sign-in after a restart before making it available on a network.

When authentication is enabled, network recovery requires an authorized
session. Keep any signed-in window open. If a new sign-in returns HTTP 503
during startup, the identity context may still be unavailable. Keep
authentication enabled.

If the error identifies a Reticulum configuration problem and you cannot
sign in, close neXt and back up both folders as described above. Check the
active Reticulum `config` file against a known working copy. Correct the
reported setting or restore that file from your backup. Reopen neXt with
the same profile and check your identity, message history and interfaces.
An unreadable configuration can trigger automatic repair with default
interfaces, so review them before reconnecting.

## If calls, radios or messages stop

Check each service separately. Reticulum TCP peers have independent status;
a connected socket alone does not prove a route to a contact. A radio can belong
to another phone or app even when its saved pairing is visible. Close the
competing connection before retrying, and preserve the existing pairing and RF
profile. For SIP, check registration, the provider, microphone permission and
the selected audio output. Test ordinary speech in both directions.

Computer sleep suspends communication. After waking, check peer/radio recovery
and send a private test message. Do not assume a previously displayed Connected
label proves current delivery. The [update guide](../updates.md) describes
verified downloads and the installation steps for each package type.
