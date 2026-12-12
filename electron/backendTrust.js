"use strict";

const { createHmac, randomBytes, timingSafeEqual, X509Certificate } = require("node:crypto");

// The backend sends its public leaf digest over its inherited stdout. Authenticate
// the record because the same stream can include messages from other sources.
function createBackendTrust() {
    let child = null;
    let pin = null;

    function launch(spawn) {
        const key = randomBytes(32);
        pin = null;
        child = null;
        const proc = spawn(key.toString("hex"));
        if (!proc?.pid) return proc;
        child = proc;
        let pending = "";
        function read(data) {
            if (child !== proc || pin) return;
            const lines = (pending + data.toString()).split("\n");
            pending = lines.pop().slice(-256);
            for (const line of lines) {
                const record = /^MESHCHAT_TLS_PIN ([a-f0-9]{64}) ([a-f0-9]{64})$/.exec(line.trim());
                if (!record) continue;
                const mac = createHmac("sha256", key).update(record[1]).digest();
                if (!timingSafeEqual(mac, Buffer.from(record[2], "hex"))) continue;
                pin = record[1];
                proc.stdout.removeListener("data", read);
                key.fill(0);
                break;
            }
        }
        function clear() {
            proc.stdout.removeListener("data", read);
            key.fill(0);
            if (child === proc) {
                child = null;
                pin = null;
            }
        }
        proc.stdout.on("data", read);
        proc.once("exit", clear);
        proc.once("error", clear);
        return proc;
    }

    function verify(request, callback) {
        if (request.hostname !== "127.0.0.1") {
            callback(-3); // Chromium's normal trust policy for other hosts.
            return;
        }
        let accepted = false;
        if (pin) {
            try {
                const cert = new X509Certificate(request.certificate.data);
                accepted = cert.fingerprint256.replaceAll(":", "").toLowerCase() === pin;
            } catch {
                // Reject missing or malformed peer certificates.
            }
        }
        callback(accepted ? 0 : -2);
    }

    function allowRequest(url) {
        const target = new URL(url);
        if (target.port !== "9338" || !["127.0.0.1", "localhost"].includes(target.hostname)) return true;
        return Boolean(pin) && target.hostname === "127.0.0.1" && ["https:", "wss:"].includes(target.protocol);
    }

    return { launch, verify, allowRequest, ready: () => Boolean(pin) };
}

module.exports = { createBackendTrust };
