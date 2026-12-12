// SPDX-License-Identifier: 0BSD
// Capture only a live page from the isolated app's literal loopback origin.
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";

const [portText, expectedOrigin, screenshot, reportFile, preloadFile] = process.argv.slice(2);
const port = Number(portText);
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error("Invalid private debugging port");
const expected = new URL(expectedOrigin);
if (expected.hostname !== "127.0.0.1" || expected.protocol !== "https:" || expected.username || expected.password)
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
const scripts = new Map();
let resolvePaused;
let sandboxEvidence;
ws.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.executionContextCreated")
        contexts.set(message.params.context.id, message.params.context);
    if (message.method === "Runtime.executionContextDestroyed") contexts.delete(message.params.executionContextId);
    if (message.method === "Debugger.scriptParsed") scripts.set(message.params.scriptId, message.params);
    if (message.method === "Debugger.paused" && resolvePaused) resolvePaused(message.params);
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
    // Electron passes `process` into the preload's function scope; it is not a
    // document global. Observe that original scope during its existing read-only
    // version getter, then immediately resume. No source or values are changed.
    await call("Debugger.enable");
    // Windows checkout may use CRLF; the verified generated file in the actual
    // frozen package uses LF. Normalize only the checkout, never observed code.
    const expectedPreload = (await readFile(preloadFile, "utf8")).replace(/\r\n/g, "\n");
    if (
        expectedPreload.length > 512 * 1024 ||
        !expectedPreload.startsWith("// SPDX-License-Identifier: 0BSD") ||
        !expectedPreload.includes('contextBridge.exposeInMainWorld("electron",')
    )
        throw new Error("The expected original preload source is invalid");
    const isolatedIds = new Set(
        [...contexts.values()]
            .filter((context) => context.auxData?.isDefault === false && context.name.includes("Electron"))
            .map((context) => context.id)
    );
    const preload = [];
    for (const script of scripts.values()) {
        // The sandbox wraps this file in an anonymous function. Match its exact
        // original bytes inside that wrapper instead of guessing a script URL.
        if (
            !isolatedIds.has(script.executionContextId) ||
            script.length < expectedPreload.length ||
            script.length > expectedPreload.length + 4096
        )
            continue;
        const original = await call("Debugger.getScriptSource", { scriptId: script.scriptId });
        if (original.scriptSource.includes(expectedPreload)) preload.push({ ...script, ...original });
    }
    if (preload.length !== 1) throw new Error("The byte-identical original preload script was not uniquely identified");
    const original = preload[0];
    const lines = original.scriptSource.split("\n");
    const getterLines = lines.flatMap((line, index) =>
        line.trim() === "return process.versions.electron;" ? [index] : []
    );
    if (getterLines.length !== 1) throw new Error("The existing read-only version getter was not found");
    const breakpoint = await call("Debugger.setBreakpoint", {
        location: { scriptId: preload[0].scriptId, lineNumber: getterLines[0] },
    });
    let paused = false;
    let timer;
    let trigger;
    try {
        const waitPaused = new Promise((resolve, reject) => {
            timer = setTimeout(() => reject(new Error("The original preload observation did not pause")), 10000);
            resolvePaused = resolve;
        });
        trigger = call("Runtime.evaluate", { expression: "window.electron.electronVersion()", returnByValue: true });
        trigger.catch(() => {});
        const event = await waitPaused;
        paused = true;
        clearTimeout(timer);
        const frames = event.callFrames.filter((frame) => frame.location.scriptId === preload[0].scriptId);
        if (!event.hitBreakpoints?.includes(breakpoint.breakpointId) || frames.length < 1)
            throw new Error("The observation did not reach the original preload getter");
        const value = await call("Debugger.evaluateOnCallFrame", {
            callFrameId: frames[0].callFrameId,
            expression:
                "({ type: process.type, sandboxed: process.sandboxed, contextIsolated: process.contextIsolated, electronVersion: process.versions.electron })",
            returnByValue: true,
            throwOnSideEffect: true,
        });
        if (value.exceptionDetails) throw new Error("The original preload security fields could not be read");
        sandboxEvidence = value.result?.value;
        if (sandboxEvidence)
            sandboxEvidence.original_preload_sha256 = createHash("sha256").update(expectedPreload).digest("hex");
        sandboxVerified =
            sandboxEvidence?.type === "renderer" &&
            sandboxEvidence.sandboxed === true &&
            sandboxEvidence.contextIsolated === true &&
            typeof sandboxEvidence.electronVersion === "string" &&
            sandboxEvidence.electronVersion.length > 0;
    } finally {
        clearTimeout(timer);
        resolvePaused = undefined;
        if (paused) await call("Debugger.resume");
        await call("Debugger.removeBreakpoint", { breakpointId: breakpoint.breakpointId });
    }
    const getter = await trigger;
    if (getter.exceptionDetails || getter.result?.value !== sandboxEvidence?.electronVersion)
        throw new Error("The original read-only getter did not finish normally");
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
                renderer_security_observation: sandboxEvidence,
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
        renderer_security_observation: sandboxEvidence,
        preload_scripts: [...scripts.values()]
            .filter((script) => script.url.includes("preload"))
            .map((script) => ({ id: script.scriptId, url: script.url })),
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
