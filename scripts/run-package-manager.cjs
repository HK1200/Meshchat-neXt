// SPDX-License-Identifier: 0BSD

// Reuse the manager running this script. On Windows, looking up pnpm through
// cross-env can select a Corepack batch shim with the wrong relative base.
// Invoke the installed native executable or JS entrypoint without cmd.exe.
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const manager = process.env.npm_execpath;
if (!manager || !path.isAbsolute(manager) || /\.(?:bat|cmd)$/i.test(manager)) {
    console.error("run-package-manager: run through pnpm with a direct package-manager entrypoint");
    process.exitCode = 1;
} else {
    const javascript = /\.(?:cjs|mjs|js)$/i.test(manager);
    const result = spawnSync(
        javascript ? process.execPath : manager,
        javascript ? [manager, ...process.argv.slice(2)] : process.argv.slice(2),
        { stdio: "inherit", shell: false }
    );
    if (result.error) {
        console.error(`run-package-manager: ${result.error.message}`);
    }
    process.exitCode = result.status ?? 1;
}
