// SPDX-License-Identifier: 0BSD

import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { afterEach, describe, expect, it } from "vitest";

const root = path.resolve(import.meta.dirname, "../..");
const runner = path.join(root, "scripts/run-package-manager.cjs");
const temporary = path.join(root, "temp-tests");
const created = [];

function run(manager, args, extra = {}) {
    const env = { ...process.env, ...extra };
    // Windows inherits this as NPM_EXECPATH on hosted runners. Node sorts
    // environment keys and passes only the first case-insensitive match;
    // remove every spelling before substituting the private test manager.
    for (const key of Object.keys(env)) {
        if (key.toLowerCase() === "npm_execpath") delete env[key];
    }
    if (manager !== undefined) env.npm_execpath = manager;
    return spawnSync(process.execPath, [runner, ...args], {
        cwd: root,
        env,
        encoding: "utf8",
        timeout: 5000,
    });
}

function fixture() {
    mkdirSync(temporary, { recursive: true });
    const dir = mkdtempSync(path.join(temporary, "package-manager-"));
    created.push(dir);
    const cli = path.join(dir, "manager with spaces & punctuation.cjs");
    writeFileSync(
        cli,
        `console.log(JSON.stringify({ args: process.argv.slice(2), platform: process.env.PLATFORM })); process.exitCode = Number(process.env.NEXT_MANAGER_TEST_EXIT || 0);\n`
    );
    return cli;
}

afterEach(() => {
    for (const dir of created.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe("nested package-manager commands", () => {
    it("preserves argument boundaries and build environment through a JS entrypoint", () => {
        const args = [
            "run",
            "build",
            "space in argument",
            'literal"quote',
            "& echo unsafe",
            "%PATH%",
            "!UNCHANGED!",
            "$(echo unsafe)",
            "line\nbreak",
            "C:\\path with spaces\\",
        ];
        const result = run(fixture(), args, {
            PLATFORM: "win32",
            NPM_EXECPATH: path.join(root, "not-the-private-test-manager.exe"),
        });
        expect(result.error).toBeUndefined();
        expect(result.status).toBe(0);
        expect(JSON.parse(result.stdout)).toEqual({ args, platform: "win32" });
    });

    it("runs a native executable directly without interpreting it as JavaScript", () => {
        const result = run(process.execPath, ["-e", "process.stdout.write(process.env.PLATFORM)"], {
            PLATFORM: "native-test",
        });
        expect(result.error).toBeUndefined();
        expect(result.status).toBe(0);
        expect(result.stdout).toBe("native-test");
    });

    it("propagates the child failure to the build", () => {
        const result = run(fixture(), [], { NEXT_MANAGER_TEST_EXIT: "42" });
        expect(result.status).toBe(42);
    });

    it.each([undefined, "relative-manager.js", path.join(root, "untrusted-manager.cmd")])(
        "rejects an absent, relative or batch entrypoint: %s",
        (manager) => {
            const result = run(manager, ["run", "build"]);
            expect(result.status).toBe(1);
            expect(result.stderr).toContain("direct package-manager entrypoint");
        }
    );
});
