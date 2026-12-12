// SPDX-License-Identifier: 0BSD

import pluginWorkerSource from "./pluginWorker.js?raw";

export const PLUGIN_SANDBOX_CHANNEL = "meshchatnext-plugin-sandbox";

// A blob Worker created by an opaque-origin document inherits that document's
// CSP. Keep all ambient network APIs unavailable; privileged operations cross
// the typed postMessage broker in PluginHost instead.
export const PLUGIN_SANDBOX_CSP = [
    "default-src 'none'",
    "script-src 'unsafe-inline' blob:",
    "worker-src blob:",
    "child-src blob:",
    "connect-src 'none'",
    "img-src 'none'",
    "media-src 'none'",
    "font-src 'none'",
    "style-src 'none'",
    "object-src 'none'",
    "frame-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
].join("; ");

const FRAME_SOURCE = `<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="${PLUGIN_SANDBOX_CSP}">
</head>
<body>
<script>
(() => {
    "use strict";
    const channel = ${JSON.stringify(PLUGIN_SANDBOX_CHANNEL)};
    let worker = null;
    let workerUrl = null;

    const send = (type, payload = {}) => {
        parent.postMessage({ channel, type, ...payload }, "*");
    };

    addEventListener("message", (event) => {
        if (event.source !== parent) {
            return;
        }
        const message = event.data;
        if (!message || message.channel !== channel) {
            return;
        }
        if (message.command === "start") {
            if (worker) {
                return;
            }
            try {
                const blob = new Blob([String(message.runtimeSource || "")], {
                    type: "text/javascript",
                });
                workerUrl = URL.createObjectURL(blob);
                worker = new Worker(workerUrl, { type: "module", name: "meshchatnext-plugin" });
                worker.onmessage = (workerEvent) => {
                    send("message", { payload: workerEvent.data });
                };
                worker.onerror = (workerEvent) => {
                    send("error", { message: workerEvent.message || "Plugin worker crashed" });
                };
            } catch (error) {
                send("error", { message: error && error.message ? error.message : String(error) });
            }
            return;
        }
        if (message.command === "post" && worker) {
            worker.postMessage(message.payload);
            return;
        }
        if (message.command === "terminate") {
            if (worker) {
                worker.terminate();
                worker = null;
            }
            if (workerUrl) {
                URL.revokeObjectURL(workerUrl);
                workerUrl = null;
            }
        }
    });

    send("ready");
})();
</script>
</body>
</html>`;

/**
 * Worker-compatible adapter backed by an opaque-origin sandboxed iframe.
 * The iframe owns the blob Worker so plugin code has neither application
 * origin credentials nor a network-capable execution context.
 */
export class PluginSandbox {
    constructor() {
        this.onmessage = null;
        this.onerror = null;
        this._messageListeners = new Set();
        this._errorListeners = new Set();
        this._pendingMessages = [];
        this._ready = false;
        this._terminated = false;

        this.frame = document.createElement("iframe");
        this.frame.hidden = true;
        this.frame.tabIndex = -1;
        this.frame.title = "Plugin sandbox";
        this.frame.setAttribute("aria-hidden", "true");
        this.frame.setAttribute("data-meshchatnext-plugin-sandbox", "");
        this.frame.setAttribute("sandbox", "allow-scripts");
        this.frame.setAttribute("referrerpolicy", "no-referrer");
        this.frame.srcdoc = FRAME_SOURCE;

        this._handleFrameMessage = this._handleFrameMessage.bind(this);
        window.addEventListener("message", this._handleFrameMessage);
        (document.body || document.documentElement).appendChild(this.frame);
    }

    _send(command, extra = {}) {
        if (this._terminated) {
            return;
        }
        this.frame.contentWindow?.postMessage(
            {
                channel: PLUGIN_SANDBOX_CHANNEL,
                command,
                ...extra,
            },
            "*"
        );
    }

    _handleFrameMessage(event) {
        if (
            this._terminated ||
            event.source !== this.frame.contentWindow ||
            !event.data ||
            event.data.channel !== PLUGIN_SANDBOX_CHANNEL
        ) {
            return;
        }
        if (event.data.type === "ready") {
            if (this._ready) {
                return;
            }
            this._ready = true;
            this._send("start", { runtimeSource: pluginWorkerSource });
            for (const payload of this._pendingMessages.splice(0)) {
                this._send("post", { payload });
            }
            return;
        }
        if (event.data.type === "message") {
            const messageEvent = { data: event.data.payload };
            if (typeof this.onmessage === "function") {
                this.onmessage(messageEvent);
            }
            for (const listener of this._messageListeners) {
                listener(messageEvent);
            }
            return;
        }
        if (event.data.type === "error") {
            const errorEvent = {
                message: event.data.message || "Plugin worker crashed",
            };
            if (typeof this.onerror === "function") {
                this.onerror(errorEvent);
            }
            for (const listener of this._errorListeners) {
                listener(errorEvent);
            }
        }
    }

    postMessage(payload) {
        if (this._terminated) {
            return;
        }
        if (!this._ready) {
            this._pendingMessages.push(payload);
            return;
        }
        this._send("post", { payload });
    }

    addEventListener(type, listener) {
        if (typeof listener !== "function") {
            return;
        }
        if (type === "message") {
            this._messageListeners.add(listener);
        } else if (type === "error") {
            this._errorListeners.add(listener);
        }
    }

    removeEventListener(type, listener) {
        if (type === "message") {
            this._messageListeners.delete(listener);
        } else if (type === "error") {
            this._errorListeners.delete(listener);
        }
    }

    terminate() {
        if (this._terminated) {
            return;
        }
        this._send("terminate");
        this._terminated = true;
        this._pendingMessages.length = 0;
        this._messageListeners.clear();
        this._errorListeners.clear();
        window.removeEventListener("message", this._handleFrameMessage);
        this.frame.remove();
    }
}
