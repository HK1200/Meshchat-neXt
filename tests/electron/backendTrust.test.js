import { describe, it } from "vitest";
import assert from "node:assert/strict";
import { createHmac, X509Certificate } from "node:crypto";
import { EventEmitter } from "node:events";
import { rootCertificates } from "node:tls";
import { createBackendTrust } from "../../electron/backendTrust.js";

function spawnStub(trust) {
    const proc = new EventEmitter();
    proc.pid = 1;
    proc.stdout = new EventEmitter();
    let key;
    trust.launch((value) => {
        key = Buffer.from(value, "hex");
        return proc;
    });
    const digest = new X509Certificate(rootCertificates[0]).fingerprint256.replaceAll(":", "").toLowerCase();
    const mac = createHmac("sha256", key).update(digest).digest("hex");
    return { proc, line: "MESHCHAT_TLS_PIN " + digest + " " + mac + "\n" };
}

function verify(trust, data, hostname = "127.0.0.1") {
    let result;
    trust.verify({ hostname, certificate: { data } }, (value) => {
        result = value;
    });
    return result;
}

describe("backend TLS ownership", () => {
    it("requires a signed pin from the current child before allowing shell traffic", () => {
        const trust = createBackendTrust();
        const { proc, line } = spawnStub(trust);
        const origin = "https://127.0.0.1:9338/";
        assert.equal(trust.allowRequest(origin), false);
        proc.stdout.emit("data", line.slice(0, -65) + "0".repeat(64) + "\n");
        assert.equal(trust.ready(), false);
        proc.stdout.emit("data", line.slice(0, 50));
        proc.stdout.emit("data", line.slice(50));
        assert.equal(trust.allowRequest(origin), true);
        assert.equal(trust.allowRequest("wss://127.0.0.1:9338/ws"), true);
        assert.equal(trust.allowRequest("http://127.0.0.1:9338/"), false);
        assert.equal(trust.allowRequest("https://localhost:9338/"), false);
        assert.equal(verify(trust, rootCertificates[0]), 0);
        assert.equal(verify(trust, rootCertificates[1]), -2);
        assert.equal(verify(trust, "invalid"), -2);
        assert.equal(verify(trust, rootCertificates[0], "example.com"), -3);
        proc.emit("exit");
        assert.equal(verify(trust, rootCertificates[0]), -2);
        assert.equal(trust.allowRequest(origin), false);
    });

    it("rejects replay after restart and ignores late exits", () => {
        const trust = createBackendTrust();
        const first = spawnStub(trust);
        const second = spawnStub(trust);
        second.proc.stdout.emit("data", first.line);
        assert.equal(trust.ready(), false);
        second.proc.stdout.emit("data", second.line);
        first.proc.emit("exit");
        assert.equal(trust.ready(), true);
        second.proc.emit("error", new Error("failed"));
        assert.equal(trust.ready(), false);
    });
});
