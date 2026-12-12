import { describe, expect, it, vi } from "vitest";
import { EventEmitter } from "node:events";
import { createRequire } from "module";

const require = createRequire(import.meta.url);
const {
    serialPortLabel,
    usbDeviceLabel,
    bluetoothDeviceLabel,
    choiceIndex,
    selectedSerialPortId,
    selectedUsbDevice,
    selectedBluetoothDeviceId,
    SESSION_PERMISSIONS,
    requestedMediaTypes,
    attachHardwareDevicePermissionHandlers,
} = require("../../electron/hardwareDevicePermissions.js");

describe("electron/hardwareDevicePermissions", () => {
    it("labels serial ports with display name and path", () => {
        expect(
            serialPortLabel({
                displayName: "RNode",
                portName: "/dev/ttyACM0",
                portId: "1",
            })
        ).toBe("RNode (/dev/ttyACM0)");
        expect(serialPortLabel({ portName: "/dev/ttyUSB0" })).toBe("/dev/ttyUSB0");
        expect(serialPortLabel({})).toBe("Serial device");
    });

    it("labels usb and bluetooth devices", () => {
        expect(usbDeviceLabel({ productName: "Heltec", vendorId: 0x10c4 })).toBe("Heltec (0x10c4)");
        expect(bluetoothDeviceLabel({ deviceName: "RNode BLE", deviceId: "aa" })).toBe("RNode BLE");
    });

    it("treats cancel and out-of-range buttons as no selection", () => {
        expect(choiceIndex(2, 2)).toBe(-1);
        expect(choiceIndex(-1, 2)).toBe(-1);
        expect(choiceIndex(0, 2)).toBe(0);
        const ports = [{ portId: "acm0" }, { portId: "usb0" }];
        expect(selectedSerialPortId(ports, 1)).toBe("usb0");
        expect(selectedSerialPortId(ports, 2)).toBe("");
        expect(selectedUsbDevice([{ productName: "x" }], 0)).toEqual({ productName: "x" });
        expect(selectedUsbDevice([{ productName: "x" }], 1)).toBeUndefined();
        expect(selectedBluetoothDeviceId([{ deviceId: "aa" }], 1)).toBe("");
    });

    it("only blanket grants non-sensitive session permissions", () => {
        expect(SESSION_PERMISSIONS.has("serial")).toBe(true);
        expect(SESSION_PERMISSIONS.has("usb")).toBe(true);
        expect(SESSION_PERMISSIONS.has("bluetooth")).toBe(true);
        expect(SESSION_PERMISSIONS.has("notifications")).toBe(true);
        expect(SESSION_PERMISSIONS.has("clipboard-sanitized-write")).toBe(true);
        expect(SESSION_PERMISSIONS.has("media")).toBe(false);
        expect(SESSION_PERMISSIONS.has("microphone")).toBe(false);
        expect(SESSION_PERMISSIONS.has("camera")).toBe(false);
        expect(SESSION_PERMISSIONS.has("clipboard-read")).toBe(false);
    });

    it("permission handlers only grant the local backend origin", () => {
        const ses = new EventEmitter();
        let checkHandler = null;
        let requestHandler = null;
        ses.setPermissionCheckHandler = (fn) => {
            checkHandler = fn;
        };
        ses.setPermissionRequestHandler = (fn) => {
            requestHandler = fn;
        };
        const showMessageBox = vi.fn();
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox },
            getParentWindow: () => null,
        });

        expect(checkHandler(null, "serial", "http://127.0.0.1:9338")).toBe(true);
        expect(checkHandler(null, "media", "https://localhost:9338/")).toBe(false);
        expect(checkHandler(null, "clipboard-read", "https://localhost:9338/")).toBe(false);
        expect(checkHandler(null, "geolocation", "http://127.0.0.1:9338")).toBe(false);
        expect(checkHandler(null, "serial", "https://evil.example")).toBe(false);
        expect(checkHandler(null, "serial", "")).toBe(false);
        expect(checkHandler(null, "serial", "http://127.0.0.1:9338@evil.example")).toBe(false);

        const callback = vi.fn();
        requestHandler(null, "serial", callback, { requestingUrl: "https://evil.example" });
        expect(callback).toHaveBeenLastCalledWith(false);
        requestHandler(null, "media", callback, {
            requestingUrl: "https://evil.example",
            mediaTypes: ["audio"],
        });
        expect(callback).toHaveBeenLastCalledWith(false);
        expect(showMessageBox).not.toHaveBeenCalled();
        requestHandler(null, "serial", callback, { requestingUrl: "http://localhost:9338/" });
        expect(callback).toHaveBeenLastCalledWith(true);
        requestHandler(null, "serial", callback, { requestingUrl: "" });
        expect(callback).toHaveBeenLastCalledWith(false);
    });

    it("requires native approval for the exact requested media types", async () => {
        const ses = new EventEmitter();
        let requestHandler = null;
        ses.setPermissionCheckHandler = vi.fn();
        ses.setPermissionRequestHandler = (fn) => {
            requestHandler = fn;
        };
        const showMessageBox = vi.fn().mockResolvedValue({ response: 1 });
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox },
            getParentWindow: () => null,
        });

        const callback = vi.fn();
        requestHandler(null, "media", callback, {
            requestingUrl: "http://127.0.0.1:9338/",
            mediaTypes: ["audio", "video"],
        });
        await vi.waitFor(() => expect(callback).toHaveBeenCalledWith(true));
        expect(showMessageBox).toHaveBeenCalledWith(
            expect.objectContaining({
                message: expect.stringContaining("microphone and camera"),
                buttons: ["Deny", "Allow"],
                cancelId: 0,
                defaultId: 0,
            })
        );
    });

    it("denies malformed media requests without prompting", () => {
        expect(requestedMediaTypes("media", { mediaTypes: [] })).toEqual([]);
        expect(requestedMediaTypes("media", { mediaTypes: ["audio", "display"] })).toEqual([]);
        expect(requestedMediaTypes("microphone", {})).toEqual(["audio"]);
        expect(requestedMediaTypes("camera", {})).toEqual(["video"]);
        expect(requestedMediaTypes("microphone", { mediaTypes: ["video"] })).toEqual([]);
        expect(requestedMediaTypes("camera", { mediaTypes: ["audio"] })).toEqual([]);

        const ses = new EventEmitter();
        let requestHandler = null;
        ses.setPermissionCheckHandler = vi.fn();
        ses.setPermissionRequestHandler = (fn) => {
            requestHandler = fn;
        };
        const showMessageBox = vi.fn();
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox },
            getParentWindow: () => null,
        });
        const callback = vi.fn();
        requestHandler(null, "media", callback, {
            requestingUrl: "http://localhost:9338/",
            mediaTypes: ["audio", "display"],
        });
        expect(callback).toHaveBeenCalledWith(false);
        expect(showMessageBox).not.toHaveBeenCalled();
    });

    it("denies clipboard reads unless the native prompt is explicitly allowed", async () => {
        const ses = new EventEmitter();
        let requestHandler = null;
        ses.setPermissionCheckHandler = vi.fn();
        ses.setPermissionRequestHandler = (fn) => {
            requestHandler = fn;
        };
        const showMessageBox = vi
            .fn()
            .mockResolvedValueOnce({ response: 0 })
            .mockResolvedValueOnce({ response: 1 });
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox },
            getParentWindow: () => null,
        });

        const denied = vi.fn();
        requestHandler(null, "clipboard-read", denied, {
            requestingUrl: "http://localhost:9338/",
        });
        await vi.waitFor(() => expect(denied).toHaveBeenCalledWith(false));

        const allowed = vi.fn();
        requestHandler(null, "clipboard-read", allowed, {
            requestingUrl: "http://localhost:9338/",
        });
        await vi.waitFor(() => expect(allowed).toHaveBeenCalledWith(true));
        expect(showMessageBox).toHaveBeenLastCalledWith(
            expect.objectContaining({
                message: expect.stringContaining("current clipboard contents"),
                buttons: ["Deny", "Allow"],
                cancelId: 0,
                defaultId: 0,
            })
        );
    });

    it("fails closed when a native permission prompt errors", async () => {
        const ses = new EventEmitter();
        let requestHandler = null;
        ses.setPermissionCheckHandler = vi.fn();
        ses.setPermissionRequestHandler = (fn) => {
            requestHandler = fn;
        };
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox: vi.fn().mockRejectedValue(new Error("dialog unavailable")) },
            getParentWindow: () => null,
        });

        const callback = vi.fn();
        requestHandler(null, "microphone", callback, {
            requestingUrl: "http://localhost:9338/",
        });
        await vi.waitFor(() => expect(callback).toHaveBeenCalledWith(false));
    });

    it("select-serial-port with an empty list callbacks empty immediately", () => {
        const ses = new EventEmitter();
        ses.setPermissionCheckHandler = vi.fn();
        ses.setPermissionRequestHandler = vi.fn();
        const callback = vi.fn();
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox: vi.fn() },
            getParentWindow: () => null,
        });
        const event = { preventDefault: vi.fn() };
        ses.emit("select-serial-port", event, [], {}, callback);
        expect(event.preventDefault).toHaveBeenCalledOnce();
        expect(callback).toHaveBeenCalledWith("");
    });

    it("select-serial-port maps dialog choice onto portId", async () => {
        const ses = new EventEmitter();
        ses.setPermissionCheckHandler = vi.fn();
        ses.setPermissionRequestHandler = vi.fn();
        const showMessageBox = vi.fn().mockResolvedValue({ response: 1 });
        attachHardwareDevicePermissionHandlers(ses, {
            dialog: { showMessageBox },
            getParentWindow: () => null,
        });
        const callback = vi.fn();
        const event = { preventDefault: vi.fn() };
        ses.emit(
            "select-serial-port",
            event,
            [
                { portId: "first", portName: "/dev/ttyACM0" },
                { portId: "second", portName: "/dev/ttyUSB0" },
            ],
            {},
            callback
        );
        await vi.waitFor(() => {
            expect(callback).toHaveBeenCalledWith("second");
        });
    });
});
