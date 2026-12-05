// SPDX-License-Identifier: 0BSD
// Capture only a live page from the isolated app's literal loopback origin.
import { writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";

const [portText, expectedOrigin, screenshot, reportFile] = process.argv.slice(2);
const port = Number(portText);
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error("Invalid private debugging port");
const expected = new URL(expectedOrigin);
if (expected.hostname !== "127.0.0.1" || expected.protocol !== "http:" || expected.username || expected.password)
    throw new Error("Only the private app origin is allowed");
const deadline = Date.now() + 90000;
let target;
let lastInventory = [];
while (Date.now() < deadline) {
    try {
        const response = await fetch(`http://127.0.0.1:${port}/json/list`, {
            redirect: "error",
            signal: AbortSignal.timeout(3000),
        });
        const text = await response.text();
        if (!response.ok || text.length > 1024 * 1024) throw new Error("Invalid debugger inventory");
        const pages = JSON.parse(text);
        if (!Array.isArray(pages) || pages.length > 32) throw new Error("Unexpected debugger inventory");
        lastInventory = pages.map((page) => ({ type: page.type, url: String(page.url).slice(0, 500) }));
        target = pages.find((page) => page.type === "page" && new URL(page.url).origin === expected.origin);
        if (target) break;
    } catch {
        /* The packaged window may still be starting. */
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
}
if (!target) {
    await writeFile(
        reportFile,
        JSON.stringify(
            {
                ok: false,
                error: "No live window opened the isolated backend",
                expectedOrigin: expected.origin,
                lastInventory,
            },
            null,
            2
        ) + "\n"
    );
    throw new Error("No live window opened the isolated backend");
}
const endpoint = new URL(target.webSocketDebuggerUrl);
if (
    endpoint.protocol !== "ws:" ||
    endpoint.hostname !== "127.0.0.1" ||
    endpoint.port !== String(port) ||
    endpoint.username ||
    endpoint.password ||
    !/^\/devtools\/page\/[A-Za-z0-9-]+$/.test(endpoint.pathname)
)
    throw new Error("Unexpected debugger endpoint");
const ws = new WebSocket(endpoint);
await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Debugger connection timeout")), 10000);
    ws.addEventListener(
        "open",
        () => {
            clearTimeout(timer);
            resolve();
        },
        { once: true }
    );
    ws.addEventListener(
        "error",
        () => {
            clearTimeout(timer);
            reject(new Error("Debugger connection failed"));
        },
        { once: true }
    );
});
let sequence = 0;
const pending = new Map();
const contexts = new Map();
ws.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.executionContextCreated")
        contexts.set(message.params.context.id, message.params.context);
    if (message.method === "Runtime.executionContextDestroyed") contexts.delete(message.params.executionContextId);
    const request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    clearTimeout(request.timer);
    if (message.error) request.reject(new Error("The live page rejected the observation"));
    else request.resolve(message.result);
});
function call(method, params = {}) {
    return new Promise((resolve, reject) => {
        const id = ++sequence;
        const timer = setTimeout(() => {
            pending.delete(id);
            reject(new Error("Live-page observation timeout"));
        }, 12000);
        pending.set(id, { resolve, reject, timer });
        ws.send(JSON.stringify({ id, method, params }));
    });
}
const expression = `(() => {
    const app = document.getElementById('app');
    const painted = element => {
        if (!element || !Array.from(element.getClientRects()).some(r => r.width > 0 && r.height > 0)) return false;
        for (let current = element; current; current = current.parentElement) {
            const style = getComputedStyle(current);
            if (current.hidden || style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
        }
        return true;
    };
    const controls = app ? Array.from(app.querySelectorAll('button,input,textarea,select,a')).filter(painted).length : 0;
    return {origin: location.origin, complete: document.readyState === 'complete', visible: document.visibilityState === 'visible',
        rootVisible: painted(app), children: app?.childElementCount ?? 0, controls,
        splashVisible: painted(document.getElementById('meshchatnext-boot-splash')),
        branded: /meshchat/i.test(app?.textContent ?? ''), width: innerWidth, height: innerHeight};
})()`;
let snapshot;
let sandboxVerified = false;
try {
    await call("Runtime.enable");
    for (let attempt = 0; attempt < 10 && !sandboxVerified; attempt++) {
        for (const context of contexts.values()) {
            if (context.auxData?.isDefault !== false || !context.name.includes("Electron")) continue;
            const result = await call("Runtime.evaluate", {
                contextId: context.id,
                returnByValue: true,
                expression:
                    "typeof process !== 'undefined' && process.type === 'renderer' && process.sandboxed === true && process.contextIsolated === true",
            });
            if (!result.exceptionDetails && result.result?.value === true) sandboxVerified = true;
        }
        if (!sandboxVerified) await new Promise((resolve) => setTimeout(resolve, 200));
    }
    if (!sandboxVerified) throw new Error("The actual renderer did not confirm sandboxing and context isolation");
    while (Date.now() < deadline) {
        const value = await call("Runtime.evaluate", { expression, returnByValue: true });
        if (value.exceptionDetails) throw new Error("The live document could not be inspected");
        snapshot = value.result?.value;
        if (
            snapshot?.origin === expected.origin &&
            snapshot.complete &&
            snapshot.visible &&
            snapshot.rootVisible &&
            snapshot.children > 0 &&
            snapshot.controls > 0 &&
            !snapshot.splashVisible &&
            snapshot.branded
        )
            break;
        await new Promise((resolve) => setTimeout(resolve, 500));
    }
    if (
        !snapshot ||
        snapshot.origin !== expected.origin ||
        !snapshot.complete ||
        !snapshot.visible ||
        !snapshot.rootVisible ||
        snapshot.children < 1 ||
        snapshot.controls < 1 ||
        snapshot.splashVisible ||
        !snapshot.branded
    )
        throw new Error("The app did not paint its actual interface");
    const capture = await call("Page.captureScreenshot", {
        format: "png",
        fromSurface: true,
        captureBeyondViewport: false,
    });
    const png = Buffer.from(capture.data, "base64");
    if (png.length < 1000 || png.length > 32 * 1024 * 1024 || png.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a")
        throw new Error("Invalid live window capture");
    const width = png.readUInt32BE(16),
        height = png.readUInt32BE(20);
    if (width < 400 || height < 250 || width > 4096 || height > 4096) throw new Error("Unexpected window dimensions");
    await writeFile(screenshot, png);
    await writeFile(
        reportFile,
        JSON.stringify(
            {
                ok: true,
                captured_utc: new Date().toISOString(),
                actual_live_page: true,
                snapshot,
                screenshot_sha256: createHash("sha256").update(png).digest("hex"),
                width,
                height,
                synthetic_profile_only: true,
                sandbox_disabled: false,
                sandboxed_preload_verified: sandboxVerified,
            },
            null,
            2
        ) + "\n"
    );
} catch (error) {
    const failure = {
        ok: false,
        error: String(error).slice(0, 500),
        captured_utc: new Date().toISOString(),
        sandboxed_preload_verified: sandboxVerified,
        snapshot: snapshot ?? null,
        contexts: [...contexts.values()]
            .slice(0, 32)
            .map((context) => ({ id: context.id, name: context.name, isDefault: context.auxData?.isDefault })),
    };
    try {
        const capture = await call("Page.captureScreenshot", {
            format: "png",
            fromSurface: true,
            captureBeyondViewport: false,
        });
        const png = Buffer.from(capture.data, "base64");
        if (png.length > 0 && png.length <= 32 * 1024 * 1024) {
            await writeFile(screenshot, png);
            failure.failed_frame_sha256 = createHash("sha256").update(png).digest("hex");
        }
    } catch {
        failure.failed_frame_unavailable = true;
    }
    await writeFile(reportFile, JSON.stringify(failure, null, 2) + "\n");
    throw error;
} finally {
    ws.close();
}
