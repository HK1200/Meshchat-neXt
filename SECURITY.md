# Security reporting

Do not post passwords, private keys, precise private locations or sensitive message contents in public issues or relay rooms.

Report security vulnerabilities through [GitHub private vulnerability reporting](https://github.com/HK1200/Meshchat-neXt/security/advisories/new), which is enabled for this repository. A public relay room or ordinary GitHub issue is not a private reporting channel. Do not include live passwords or private identity keys in a report; use a minimal reproduction with disposable data.

For general, non-sensitive bugs and support, see [README.md](README.md). Include the affected version, platform, reproduction steps and a description of the impact. Review and redact diagnostic files before sharing them.

The reporting destination belongs to this project. No inherited upstream contact should be assumed to accept neXt security reports.

## CI scanner availability

The supplemental Argus supply-chain indicator action became unavailable upstream in November 2026. Its pinned repository returns HTTP 404, so the workflow reports the missing scan explicitly instead of preventing the dependency-audit job from starting. The pip-audit, Trivy dependency/configuration, gitleaks, CodeQL and Scorecard checks remain enabled. This does not represent an Argus scan passing.

## Archive and glob build dependencies

Build tools pin `tar` 8.2.3. This version covers the archive parsing fixes for
[GHSA-2h56-6pjq-xv8m](https://github.com/advisories/GHSA-2h56-6pjq-xv8m)
and [GHSA-qxp6-2fh7-hvwj](https://github.com/advisories/GHSA-qxp6-2fh7-hvwj)
and retains the `ReadEntry.arrayBuffer()` fix for
[GHSA-q6pp-gp3x-fc7h](https://github.com/advisories/GHSA-q6pp-gp3x-fc7h).
The 8.2.3 pin also includes fixes for
[GHSA-4fq2-59rh-c7cw](https://github.com/advisories/GHSA-4fq2-59rh-c7cw)
and [GHSA-q375-c72j-q2hj](https://github.com/advisories/GHSA-q375-c72j-q2hj).

Build tools pin `glob` 15.0.20 for directory filtering fixes in
[GHSA-ph72-6qx5-m2gq](https://github.com/advisories/GHSA-ph72-6qx5-m2gq)
and [GHSA-w4g8-mp59-hhc3](https://github.com/advisories/GHSA-w4g8-mp59-hhc3).
This version also includes the absolute ignore pattern fixes for
[GHSA-hp5p-9wvv-f553](https://github.com/advisories/GHSA-hp5p-9wvv-f553)
and [GHSA-c2rc-mfgr-7g6v](https://github.com/advisories/GHSA-c2rc-mfgr-7g6v).

Build tools use `minimatch` 11.0.31 to address
[GHSA-p9q2-3w37-w9wr](https://github.com/advisories/GHSA-p9q2-3w37-w9wr).
The seven-day release age policy has exact exceptions for these build
dependencies and their matchers. The new exceptions cover only
`glob@15.0.20` and its required `path-scurry@4.1.8`.

The [upstream 8.x release](https://github.com/isaacs/node-tar/releases/tag/v8.0.0)
repairs archive parsing, symlink escapes, and extraction deadlocks. The previous
7.x assessment covered only GHSA-25mm-r35j-6hgm; it does not cover the additional
advisories published afterward and must not be used to dismiss them.

The pinned patch for node-gyp 12.2.0 changes its streamed extraction destination
to tar's async `input` API. Node's pipeline still handles stream errors and
cancellation, the original SHA-256 transform still runs, and node-gyp still
checks the downloaded checksum before copying headers into the build cache.
Its file extraction and app-builder-lib's file extraction/archive creation use
interfaces retained by tar 8. The existing Node.js 24 minimum satisfies tar's
Node.js 22 minimum. No package lifecycle scripts are added by this repair.

`node scripts/ci/test-tar-build-consumers.cjs` runs the actual node-gyp installer
against private loopback fixtures. It verifies local and streamed header
installation, filtering, checksum rejection, truncated archives, missing
hardlinks and escaping symlinks, including rollback without hanging. It is
included in the frontend CI task. A local packaging check also exercised actual
app-builder-lib archive creation and verified the extracted bytes. Dependency
scans remain enabled; the lockfile and the consumer patch are integrity pinned.

## WebSocket dependencies in browser tests

Lighthouse uses `ws` 7.5.16 and Puppeteer uses `ws` 8.23.4 in the lockfile.
The overrides keep the two major versions separate and require the fixes for
[GHSA-w7p6-25gg-jppr](https://github.com/advisories/GHSA-w7p6-25gg-jppr)
and [GHSA-25qv-j4h4-x525](https://github.com/advisories/GHSA-25qv-j4h4-x525).
