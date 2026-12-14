// SPDX-License-Identifier: MIT
// Android may still dispatch WebSocket events to a paused WebView.
export function canReadConversation() {
    if (typeof document !== "undefined" && document.visibilityState === "hidden") return false;
    const android = typeof window !== "undefined" && window.MeshchatNextAndroid;
    if (!android?.isConversationUiForeground) return true;
    try {
        return android.isConversationUiForeground() === true;
    } catch {
        // The activity may already be tearing down. Refresh unread state on resume.
        return false;
    }
}
