"use strict";

const fs = require("node:fs");
const { randomUUID } = require("node:crypto");

function createDatabaseRestoreController({
    dialog,
    getParentWindow,
    runRestore,
    fileExists = fs.existsSync,
    createToken = randomUUID,
}) {
    let pendingRestore = null;

    function issueRestoreCapability(backupPath, ownerId) {
        pendingRestore = null;
        if (!backupPath || typeof backupPath !== "string" || ownerId == null) {
            return null;
        }
        const restoreToken = createToken();
        pendingRestore = { restoreToken, backupPath, ownerId };
        return restoreToken;
    }

    async function pickDatabaseBackup(ownerId) {
        pendingRestore = null;
        const win = getParentWindow();
        if (!win) {
            return null;
        }
        const { canceled, filePaths } = await dialog.showOpenDialog(win, {
            properties: ["openFile"],
            filters: [{ name: "Meshchat neXt backup", extensions: ["zip"] }],
        });
        if (canceled || !filePaths || filePaths.length === 0) {
            return null;
        }
        return issueRestoreCapability(filePaths[0], ownerId);
    }

    async function restoreDatabaseBackup(restoreToken, ownerId) {
        const authorization = pendingRestore;
        if (
            !authorization ||
            !restoreToken ||
            typeof restoreToken !== "string" ||
            restoreToken !== authorization.restoreToken ||
            ownerId !== authorization.ownerId
        ) {
            return { ok: false, error: "Restore authorization is missing or expired." };
        }

        // Consume before any asynchronous work so confirmation cannot be raced
        // or replayed to run the destructive maintenance task more than once.
        pendingRestore = null;
        const backupPath = authorization.backupPath;
        if (!fileExists(backupPath)) {
            return { ok: false, error: "Backup file was not found." };
        }

        const win = getParentWindow();
        if (!win) {
            return { ok: false, error: "Restore confirmation is unavailable." };
        }
        const { response } = await dialog.showMessageBox(win, {
            type: "warning",
            title: "Restore database backup?",
            message: "Replace the current database and identity?",
            detail: `This will replace your messages, contacts, settings, and Reticulum identity with data from ${JSON.stringify(backupPath)}.\n\nOnly continue if you trust this backup.`,
            buttons: ["Cancel", "Restore backup"],
            defaultId: 0,
            cancelId: 0,
            noLink: true,
        });
        if (response !== 1) {
            return { ok: false, canceled: true, error: "Database restore was canceled." };
        }
        return await runRestore(backupPath);
    }

    return {
        issueRestoreCapability,
        pickDatabaseBackup,
        restoreDatabaseBackup,
    };
}

module.exports = { createDatabaseRestoreController };
