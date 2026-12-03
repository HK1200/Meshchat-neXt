// SPDX-License-Identifier: 0BSD
import { afterEach, describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const helper = path.resolve(process.cwd(), "scripts/ensure-micron-parser-package.js");
const temporary = [];
afterEach(() => {
    for (const folder of temporary.splice(0)) fs.rmSync(folder, { recursive: true, force: true });
});

function fixture(installed) {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), "micron-provenance-"));
    temporary.push(folder);
    for (const name of ["scripts", "vendor/micron-parser-js/js", "node_modules/micron-parser/js"])
        fs.mkdirSync(path.join(folder, name), { recursive: true });
    fs.copyFileSync(helper, path.join(folder, "scripts/check.js"));
    fs.writeFileSync(path.join(folder, "vendor/micron-parser-js/js/micron-parser.js"), "reviewed parser bytes\n");
    fs.writeFileSync(path.join(folder, "node_modules/micron-parser/js/micron-parser.js"), installed);
    return folder;
}

describe("bundled Micron parser provenance", () => {
    it("accepts the reviewed bytes and creates only missing package metadata", () => {
        const folder = fixture("reviewed parser bytes\n");
        execFileSync(process.execPath, [path.join(folder, "scripts/check.js")]);
        const metadata = JSON.parse(
            fs.readFileSync(path.join(folder, "node_modules/micron-parser/package.json"), "utf8")
        );
        expect(metadata.main).toBe("js/micron-parser.js");
        expect(fs.readFileSync(path.join(folder, "node_modules/micron-parser/js/micron-parser.js"), "utf8")).toBe(
            "reviewed parser bytes\n"
        );
    });

    it("rejects a stale installed cache without modifying either parser", () => {
        const folder = fixture("older cached parser bytes\n");
        expect(() =>
            execFileSync(process.execPath, [path.join(folder, "scripts/check.js")], { stdio: "pipe" })
        ).toThrow();
        expect(fs.readFileSync(path.join(folder, "node_modules/micron-parser/js/micron-parser.js"), "utf8")).toBe(
            "older cached parser bytes\n"
        );
        expect(fs.readFileSync(path.join(folder, "vendor/micron-parser-js/js/micron-parser.js"), "utf8")).toBe(
            "reviewed parser bytes\n"
        );
        expect(fs.existsSync(path.join(folder, "node_modules/micron-parser/package.json"))).toBe(false);
    });
});
