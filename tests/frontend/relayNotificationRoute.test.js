// SPDX-License-Identifier: 0BSD
import { describe, it, expect, vi, afterEach } from "vitest";
import NotificationUtils from "../../meshchatnext/src/frontend/js/NotificationUtils.js";
import {
    relayNotificationDestination,
    relayNotificationRoute,
} from "../../meshchatnext/src/frontend/js/relayNotificationRoute.js";

const hub = "a".repeat(32);
describe("Relay Chat native notification routes", () => {
    it("uses the same room key as the native background bridge", () => {
        expect(relayNotificationDestination(hub.toUpperCase(), " General Chat ")).toBe(
            `rrc-${hub}-67656e6572616c2063686174`
        );
        expect(relayNotificationDestination(hub, "café")).toBe(`rrc-${hub}-636166c3a9`);
    });
    it("opens the existing room without approving or importing a hub", () => {
        expect(relayNotificationRoute(`meshchatnext://app/relay-chat?hub=${hub}&room=General%20Chat`)).toEqual({
            name: "relay-chat",
            query: { hub, room: "general chat" },
        });
    });
    it.each(["", "bad\nroom", "x".repeat(1025)])("rejects an invalid room context: %s", (room) => {
        expect(relayNotificationDestination(hub, room)).toBe("");
        expect(
            relayNotificationRoute(`meshchatnext://app/relay-chat?hub=${hub}&room=${encodeURIComponent(room)}`)
        ).toEqual({ name: "relay-chat" });
    });
    it("keeps query punctuation in the room name, never as a second target", () => {
        const room = "café &room=other/<script>";
        expect(
            relayNotificationRoute(`meshchatnext://app/relay-chat?hub=${hub}&room=${encodeURIComponent(room)}`)
        ).toEqual({ name: "relay-chat", query: { hub, room } });
        expect(relayNotificationDestination("bad", "general")).toBe("");
    });
});

afterEach(() => {
    delete window.MeshchatNextAndroid;
    NotificationUtils._relayContext = "";
    NotificationUtils._meshCoreContext = "";
    NotificationUtils._rnsNotificationContext = [];
    NotificationUtils._notificationDnd = false;
});
describe("open relay room notification context", () => {
    it("keeps all networks separate and clears only the room when leaving", () => {
        const set = vi.fn();
        window.MeshchatNextAndroid = {
            getPlatform: () => "android",
            setOpenConversationHashes: set,
            setDoNotDisturbEnabled: vi.fn(),
        };
        NotificationUtils.syncAndroidNotificationContext([hub], true);
        NotificationUtils.setMeshCoreNotificationContext("meshcore-" + hub + hub);
        const room = relayNotificationDestination(hub, "general");
        NotificationUtils.setRelayNotificationContext(room);
        expect(set).toHaveBeenLastCalledWith(`${hub},meshcore-${hub}${hub},${room}`);
        expect(window.MeshchatNextAndroid.setDoNotDisturbEnabled).toHaveBeenLastCalledWith(true);
        NotificationUtils.setRelayNotificationContext("");
        expect(set).toHaveBeenLastCalledWith(`${hub},meshcore-${hub}${hub}`);
    });
});
