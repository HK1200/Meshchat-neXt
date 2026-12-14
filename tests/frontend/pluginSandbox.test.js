// SPDX-License-Identifier: 0BSD

import { afterEach, describe, expect, it, vi } from "vitest";
import {
    PLUGIN_SANDBOX_CHANNEL,
    PLUGIN_SANDBOX_CSP,
    PluginSandbox,
} from "../../meshchatnext/src/frontend/js/plugins/pluginSandbox.js";

afterEach(() => {
    document.querySelectorAll("iframe[data-meshchatnext-plugin-sandbox]").forEach((frame) => frame.remove());
});

describe("PluginSandbox", () => {
    it("creates an opaque sandbox with no ambient network access", () => {
        const sandbox = new PluginSandbox();
        const frame = sandbox.frame;

        expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
        expect(frame.getAttribute("sandbox")).not.toContain("allow-same-origin");
        expect(frame.getAttribute("referrerpolicy")).toBe("no-referrer");
        expect(frame.srcdoc).toContain(`content="${PLUGIN_SANDBOX_CSP}"`);
        expect(PLUGIN_SANDBOX_CSP).toContain("default-src 'none'");
        expect(PLUGIN_SANDBOX_CSP).toContain("connect-src 'none'");
        expect(PLUGIN_SANDBOX_CSP).toContain("worker-src blob:");
        expect(PLUGIN_SANDBOX_CSP).toContain("form-action 'none'");
        expect(PLUGIN_SANDBOX_CSP).not.toContain("'self'");

        sandbox.terminate();
        expect(frame.isConnected).toBe(false);
    });

    it("preserves queued init and typed worker messages", () => {
        const sandbox = new PluginSandbox();
        const frameWindow = sandbox.frame.contentWindow;
        const post = vi.spyOn(frameWindow, "postMessage");
        const init = { type: "init", pluginId: "com.example.safe" };
        const onMessage = vi.fn();
        const listener = vi.fn();
        sandbox.onmessage = onMessage;
        sandbox.addEventListener("message", listener);

        sandbox.postMessage(init);
        sandbox._handleFrameMessage({
            source: frameWindow,
            data: { channel: PLUGIN_SANDBOX_CHANNEL, type: "ready" },
        });

        expect(post).toHaveBeenNthCalledWith(
            1,
            expect.objectContaining({
                channel: PLUGIN_SANDBOX_CHANNEL,
                command: "start",
                runtimeSource: expect.stringContaining("handleWorkerMessage"),
            }),
            "*"
        );
        expect(post).toHaveBeenNthCalledWith(
            2,
            {
                channel: PLUGIN_SANDBOX_CHANNEL,
                command: "post",
                payload: init,
            },
            "*"
        );

        const payload = { type: "ui", descriptor: { type: "text", value: "ok" } };
        sandbox._handleFrameMessage({
            source: frameWindow,
            data: { channel: PLUGIN_SANDBOX_CHANNEL, type: "message", payload },
        });
        expect(onMessage).toHaveBeenCalledWith({ data: payload });
        expect(listener).toHaveBeenCalledWith({ data: payload });

        sandbox.terminate();
    });

    it("preserves worker error reporting", () => {
        const sandbox = new PluginSandbox();
        const onError = vi.fn();
        const listener = vi.fn();
        sandbox.onerror = onError;
        sandbox.addEventListener("error", listener);

        sandbox._handleFrameMessage({
            source: sandbox.frame.contentWindow,
            data: {
                channel: PLUGIN_SANDBOX_CHANNEL,
                type: "error",
                message: "activation failed",
            },
        });

        expect(onError).toHaveBeenCalledWith({ message: "activation failed" });
        expect(listener).toHaveBeenCalledWith({ message: "activation failed" });
        sandbox.terminate();
    });

    it("ignores messages from any other browsing context", () => {
        const sandbox = new PluginSandbox();
        const onMessage = vi.fn();
        sandbox.onmessage = onMessage;

        sandbox._handleFrameMessage({
            source: window,
            data: {
                channel: PLUGIN_SANDBOX_CHANNEL,
                type: "message",
                payload: { type: "request", kind: "manager" },
            },
        });

        expect(onMessage).not.toHaveBeenCalled();
        sandbox.terminate();
    });
});
