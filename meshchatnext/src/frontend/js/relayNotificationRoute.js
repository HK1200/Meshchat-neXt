// SPDX-License-Identifier: 0BSD

export function relayNotificationDestination(hub, room) {
    if (typeof hub !== "string" || !/^[0-9a-f]{32}$/i.test(hub) || typeof room !== "string") return "";
    const name = room.trim().toLowerCase();
    if (!name || Array.from(name).some((character) => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127))
        return "";
    const bytes = new TextEncoder().encode(name);
    if (bytes.length > 1024) return "";
    return `rrc-${hub.toLowerCase()}-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

export function relayNotificationRoute(uri) {
    const link = new URL(uri);
    const hub = link.searchParams.get("hub"),
        room = link.searchParams.get("room");
    if (
        link.protocol !== "meshchatnext:" ||
        link.hostname !== "app" ||
        link.pathname !== "/relay-chat" ||
        !relayNotificationDestination(hub, room)
    ) {
        return { name: "relay-chat" };
    }
    // Opening a notice only selects a room; it never adds a hub or saves a key.
    return { name: "relay-chat", query: { hub: hub.toLowerCase(), room: room.trim().toLowerCase() } };
}
