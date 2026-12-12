"use strict";

const { isLocalBackendUrl } = require("./shellOrigin");

const HARDWARE_PERMISSIONS = new Set(["serial", "usb", "bluetooth", "hid"]);
const SESSION_PERMISSIONS = new Set([
    ...HARDWARE_PERMISSIONS,
    "notifications",
    "clipboard-sanitized-write",
    "fullscreen",
    "pointerLock",
]);
const MEDIA_PERMISSIONS = new Set(["media", "microphone", "camera"]);
const MEDIA_TYPES = new Set(["audio", "video"]);

function serialPortLabel(port) {
    const displayName = port && port.displayName ? String(port.displayName) : "";
    const portName = port && port.portName ? String(port.portName) : "";
    if (displayName && portName && displayName !== portName) {
        return `${displayName} (${portName})`;
    }
    return displayName || portName || "Serial device";
}

function usbDeviceLabel(device) {
    const product = (device && (device.productName || device.productId)) || "USB device";
    if (device && device.vendorId != null) {
        return `${product} (0x${Number(device.vendorId).toString(16)})`;
    }
    return String(product);
}

function bluetoothDeviceLabel(device) {
    return (device && (device.deviceName || device.deviceId)) || "Bluetooth device";
}

function choiceIndex(buttonIndex, itemCount) {
    if (!Number.isInteger(buttonIndex) || buttonIndex < 0 || buttonIndex >= itemCount) {
        return -1;
    }
    return buttonIndex;
}

function selectedSerialPortId(portList, buttonIndex) {
    const idx = choiceIndex(buttonIndex, portList.length);
    if (idx < 0) {
        return "";
    }
    return portList[idx].portId || "";
}

function selectedUsbDevice(deviceList, buttonIndex) {
    const idx = choiceIndex(buttonIndex, deviceList.length);
    if (idx < 0) {
        return undefined;
    }
    return deviceList[idx];
}

function selectedBluetoothDeviceId(deviceList, buttonIndex) {
    const idx = choiceIndex(buttonIndex, deviceList.length);
    if (idx < 0) {
        return "";
    }
    return deviceList[idx].deviceId || "";
}

async function pickFromList(dialogApi, parentWindow, title, message, labels) {
    const buttons = labels.concat(["Cancel"]);
    const options = {
        type: "question",
        title,
        message,
        buttons,
        cancelId: buttons.length - 1,
        defaultId: 0,
        noLink: true,
    };
    const result = parentWindow
        ? await dialogApi.showMessageBox(parentWindow, options)
        : await dialogApi.showMessageBox(options);
    return choiceIndex(result.response, labels.length);
}

function requestedMediaTypes(permission, details) {
    if (permission === "microphone" || permission === "camera") {
        const expected = permission === "microphone" ? "audio" : "video";
        const declared = details && Array.isArray(details.mediaTypes) ? details.mediaTypes : null;
        if (declared && (declared.length === 0 || declared.some((mediaType) => mediaType !== expected))) {
            return [];
        }
        return [expected];
    }
    if (permission !== "media") {
        return [];
    }
    const requested = details && Array.isArray(details.mediaTypes) ? details.mediaTypes : [];
    if (requested.length === 0 || requested.some((mediaType) => !MEDIA_TYPES.has(mediaType))) {
        return [];
    }
    return [...new Set(requested)];
}

async function confirmPermission(dialogApi, parentWindow, options) {
    const result = parentWindow
        ? await dialogApi.showMessageBox(parentWindow, options)
        : await dialogApi.showMessageBox(options);
    return Boolean(result && result.response === 1);
}

function confirmMediaPermission(dialogApi, parentWindow, mediaTypes) {
    const description =
        mediaTypes.length === 2 ? "microphone and camera" : mediaTypes[0] === "audio" ? "microphone" : "camera";
    return confirmPermission(dialogApi, parentWindow, {
        type: "warning",
        title: "Allow media access?",
        message: `Allow Meshchat neXt to use the ${description}?`,
        detail: `Choose Allow only if you just started a feature that needs the ${description}.`,
        buttons: ["Deny", "Allow"],
        cancelId: 0,
        defaultId: 0,
        noLink: true,
    });
}

function confirmClipboardRead(dialogApi, parentWindow) {
    return confirmPermission(dialogApi, parentWindow, {
        type: "warning",
        title: "Allow clipboard access?",
        message: "Allow Meshchat neXt to read the current clipboard contents?",
        detail: "Choose Allow only if you just selected a paste action in Meshchat neXt.",
        buttons: ["Deny", "Allow"],
        cancelId: 0,
        defaultId: 0,
        noLink: true,
    });
}

function resolvePermissionDecision(decision, callback) {
    void decision.then(
        (allowed) => callback(allowed === true),
        () => callback(false)
    );
}

function attachHardwareDevicePermissionHandlers(ses, deps) {
    const dialogApi = deps.dialog;
    const getParentWindow = deps.getParentWindow;

    // Routine permissions are granted only to the local backend origin. Any
    // other origin is denied, and sensitive media/clipboard permissions need
    // a separate native user decision for each request below.
    ses.setPermissionCheckHandler((webContents, permission, requestingOrigin, details) => {
        const origin =
            typeof requestingOrigin === "string" && requestingOrigin
                ? requestingOrigin
                : details && typeof details.requestingUrl === "string"
                  ? details.requestingUrl
                  : webContents && typeof webContents.getURL === "function"
                    ? webContents.getURL()
                    : "";
        if (!isLocalBackendUrl(origin)) {
            return false;
        }
        return SESSION_PERMISSIONS.has(permission);
    });
    ses.setPermissionRequestHandler((webContents, permission, callback, details) => {
        const origin =
            details && typeof details.requestingUrl === "string" && details.requestingUrl
                ? details.requestingUrl
                : webContents && typeof webContents.getURL === "function"
                  ? webContents.getURL()
                  : "";
        if (!isLocalBackendUrl(origin)) {
            callback(false);
            return;
        }
        if (SESSION_PERMISSIONS.has(permission)) {
            callback(true);
            return;
        }
        if (permission === "clipboard-read") {
            resolvePermissionDecision(confirmClipboardRead(dialogApi, getParentWindow()), callback);
            return;
        }
        if (MEDIA_PERMISSIONS.has(permission)) {
            const mediaTypes = requestedMediaTypes(permission, details);
            if (mediaTypes.length === 0) {
                callback(false);
                return;
            }
            resolvePermissionDecision(confirmMediaPermission(dialogApi, getParentWindow(), mediaTypes), callback);
            return;
        }
        callback(false);
    });

    ses.on("select-serial-port", (event, portList, _webContents, callback) => {
        event.preventDefault();
        const list = Array.isArray(portList) ? portList : [];
        if (list.length === 0) {
            callback("");
            return;
        }
        void pickFromList(
            dialogApi,
            getParentWindow(),
            "Select serial port",
            "Choose the RNode or serial adapter to use.",
            list.map(serialPortLabel)
        ).then((idx) => {
            callback(selectedSerialPortId(list, idx));
        });
    });

    ses.on("select-usb-device", (event, details, callback) => {
        event.preventDefault();
        const list = details && Array.isArray(details.deviceList) ? details.deviceList : [];
        if (list.length === 0) {
            callback();
            return;
        }
        void pickFromList(
            dialogApi,
            getParentWindow(),
            "Select USB device",
            "Choose the USB device to use.",
            list.map(usbDeviceLabel)
        ).then((idx) => {
            callback(selectedUsbDevice(list, idx));
        });
    });

    ses.on("select-bluetooth-device", (event, deviceList, callback) => {
        event.preventDefault();
        const list = Array.isArray(deviceList) ? deviceList : [];
        if (list.length === 0) {
            callback("");
            return;
        }
        void pickFromList(
            dialogApi,
            getParentWindow(),
            "Select Bluetooth device",
            "Choose the Bluetooth device to use.",
            list.map(bluetoothDeviceLabel)
        ).then((idx) => {
            callback(selectedBluetoothDeviceId(list, idx));
        });
    });
}

module.exports = {
    HARDWARE_PERMISSIONS,
    SESSION_PERMISSIONS,
    serialPortLabel,
    usbDeviceLabel,
    bluetoothDeviceLabel,
    choiceIndex,
    selectedSerialPortId,
    selectedUsbDevice,
    selectedBluetoothDeviceId,
    requestedMediaTypes,
    attachHardwareDevicePermissionHandlers,
};
