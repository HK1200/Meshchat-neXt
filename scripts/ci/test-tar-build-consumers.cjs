// SPDX-License-Identifier: 0BSD
// Exercise the real patched node-gyp installer, including its checksum gate.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { spawn } = require("node:child_process");
const fs = require("node:fs/promises");
const http = require("node:http");
const path = require("node:path");
const { test } = require("node:test");
const tar = require("tar");

const version = "22.0.0";
const prefix = `node-v${version}`;
const archiveName = `${prefix}-headers.tar.gz`;
const installer = require.resolve("node-gyp/bin/node-gyp.js");
const sha = (data) => createHash("sha256").update(data).digest("hex");

async function fixture(run) {
    const parent = path.resolve("temp-tests");
    await fs.mkdir(parent, { recursive: true });
    const root = await fs.mkdtemp(path.join(parent, "tar-consumer-"));
    try {
        await run(root);
    } finally {
        await fs.rm(root, { recursive: true, force: true });
    }
}

async function headers(root) {
    const source = path.join(root, "source");
    await fs.mkdir(path.join(source, prefix, "include/node"), { recursive: true });
    await fs.writeFile(path.join(source, prefix, "include/node/node.h"), "/* fixture header */\n");
    await fs.writeFile(path.join(source, prefix, "common.gypi"), "{'variables': {}}\n");
    await fs.writeFile(path.join(source, prefix, "excluded.txt"), "not a build input");
    const archive = path.join(root, archiveName);
    await tar.create({ file: archive, cwd: source, gzip: true }, [prefix]);
    return archive;
}

async function install(root, args) {
    const child = spawn(
        process.execPath,
        [installer, "install", `--target=${version}`, `--devdir=${path.join(root, "dev")}`, ...args],
        {
            env: { ...process.env, NODE_GYP_NULL_LOGGER: "true", TMPDIR: root, TMP: root, TEMP: root },
            stdio: ["ignore", "pipe", "pipe"],
        }
    );
    let output = "";
    for (const stream of [child.stdout, child.stderr])
        stream.on("data", (data) => {
            output += data;
        });
    const timer = setTimeout(() => child.kill("SIGKILL"), 10000);
    try {
        const code = await new Promise((resolve, reject) => {
            child.once("error", reject);
            child.once("close", resolve);
        });
        return { code, output };
    } finally {
        clearTimeout(timer);
    }
}

async function serve(data, checksum, run) {
    const server = http.createServer((req, res) => {
        if (req.url === `/v${version}/${archiveName}`) res.end(data);
        else if (req.url === `/v${version}/SHASUMS256.txt`) res.end(`${checksum}  ${archiveName}\n`);
        else {
            res.statusCode = 404;
            res.end();
        }
    });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    try {
        await run(`http://127.0.0.1:${server.address().port}`);
    } finally {
        server.closeAllConnections();
        await new Promise((resolve) => server.close(resolve));
    }
}

async function accepted(root, result) {
    assert.equal(result.code, 0, result.output);
    const dest = path.join(root, "dev", version);
    assert.equal(await fs.readFile(path.join(dest, "include/node/node.h"), "utf8"), "/* fixture header */\n");
    assert.equal(await fs.readFile(path.join(dest, "common.gypi"), "utf8"), "{'variables': {}}\n");
    assert.equal(await fs.readFile(path.join(dest, "installVersion"), "utf8"), "11\n");
    await assert.rejects(fs.access(path.join(dest, "excluded.txt")));
}

async function rejected(root, result) {
    assert.notEqual(result.code, 0, "Unsafe or corrupt headers were accepted");
    assert.notEqual(result.code, null, "Extraction timed out instead of reporting failure");
    await assert.rejects(fs.access(path.join(root, "dev", version)));
}

// Small standard ustar records let us verify hostile archives without relying
// on the repaired writer to generate malformed or unsafe input.
function record(name, type, link = "") {
    const header = Buffer.alloc(512);
    const string = (offset, length, value) => header.write(value, offset, length, "ascii");
    string(0, 100, name);
    string(100, 8, "0000644\0");
    string(108, 8, "0000000\0");
    string(116, 8, "0000000\0");
    string(124, 12, "00000000000\0");
    string(136, 12, "00000000000\0");
    header.fill(32, 148, 156);
    string(156, 1, type);
    string(157, 100, link);
    string(257, 6, "ustar\0");
    string(263, 2, "00");
    const checksum = header.reduce((sum, byte) => sum + byte, 0);
    string(148, 8, `${checksum.toString(8).padStart(6, "0")}\0 `);
    return Buffer.concat([header, Buffer.alloc(1024)]);
}

test("tar security repair is the sole resolved major", () => {
    assert.equal(require("tar/package.json").version, "8.1.12");
    for (const consumer of ["node-gyp", "app-builder-lib", "cacache"]) {
        assert.equal(
            require.resolve("tar", { paths: [path.dirname(require.resolve(consumer))] }),
            require.resolve("tar")
        );
    }
});

test("node-gyp installs local header files with filtering and strip", () =>
    fixture(async (root) => {
        await accepted(root, await install(root, [`--tarball=${await headers(root)}`]));
    }));

test("node-gyp streams headers through the original checksum gate", () =>
    fixture(async (root) => {
        const data = await fs.readFile(await headers(root));
        await serve(data, sha(data), async (url) => accepted(root, await install(root, [`--dist-url=${url}`])));
    }));

test("node-gyp rejects checksum mismatch and rolls back", () =>
    fixture(async (root) => {
        const data = await fs.readFile(await headers(root));
        await serve(data, "0".repeat(64), async (url) => rejected(root, await install(root, [`--dist-url=${url}`])));
    }));

test("node-gyp rejects truncated compressed input and rolls back", () =>
    fixture(async (root) => {
        const data = await fs.readFile(await headers(root));
        const truncated = data.subarray(0, Math.floor(data.length / 2));
        await serve(truncated, sha(truncated), async (url) =>
            rejected(root, await install(root, [`--dist-url=${url}`]))
        );
    }));

for (const mode of ["file", "stream"]) {
    for (const [kind, data] of [
        ["missing hardlink", record(`${prefix}/missing.h`, "1", `${prefix}/absent.h`)],
        ["escaping symlink", record(`${prefix}/outside.h`, "2", "../../outside.h")],
    ]) {
        test(`node-gyp ${mode} rejects ${kind} without hanging or escaping`, () =>
            fixture(async (root) => {
                const archive = path.join(root, "hostile.tar");
                await fs.writeFile(archive, data);
                if (mode === "file") await rejected(root, await install(root, [`--tarball=${archive}`]));
                else
                    await serve(data, sha(data), async (url) =>
                        rejected(root, await install(root, [`--dist-url=${url}`]))
                    );
                await assert.rejects(fs.access(path.join(root, "outside.h")));
            }));
    }
}
