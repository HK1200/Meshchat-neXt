import { createRequire } from "node:module";
import { describe, expect, it, vi } from "vitest";

const require = createRequire(import.meta.url);
const { createDatabaseRestoreController } = require("../../electron/databaseRestoreAuthorization.js");

function createHarness(overrides = {}) {
    const dialog = {
        showOpenDialog: vi.fn(),
        showMessageBox: vi.fn().mockResolvedValue({ response: 1 }),
    };
    const runRestore = vi.fn().mockResolvedValue({ ok: true });
    const controller = createDatabaseRestoreController({
        dialog,
        getParentWindow: () => ({ id: "main-window" }),
        runRestore,
        fileExists: () => true,
        createToken: () => "main-issued-token",
        ...overrides,
    });
    return { controller, dialog, runRestore };
}

describe("electron/databaseRestoreAuthorization", () => {
    it("rejects renderer paths while preserving the issued capability", async () => {
        const { controller, dialog, runRestore } = createHarness();
        controller.issueRestoreCapability("/safe/backup.zip", 7);

        await expect(controller.restoreDatabaseBackup("/tmp/attacker.zip", 7)).resolves.toEqual({
            ok: false,
            error: "Restore authorization is missing or expired.",
        });
        expect(dialog.showMessageBox).not.toHaveBeenCalled();
        expect(runRestore).not.toHaveBeenCalled();

        await expect(controller.restoreDatabaseBackup("main-issued-token", 7)).resolves.toEqual({ ok: true });
        expect(runRestore).toHaveBeenCalledWith("/safe/backup.zip");
    });

    it("binds capabilities to their renderer and consumes them once", async () => {
        const { controller, dialog, runRestore } = createHarness();
        controller.issueRestoreCapability("/safe/backup.zip", 7);

        await expect(controller.restoreDatabaseBackup("main-issued-token", 8)).resolves.toEqual({
            ok: false,
            error: "Restore authorization is missing or expired.",
        });
        expect(dialog.showMessageBox).not.toHaveBeenCalled();

        await expect(controller.restoreDatabaseBackup("main-issued-token", 7)).resolves.toEqual({ ok: true });
        await expect(controller.restoreDatabaseBackup("main-issued-token", 7)).resolves.toEqual({
            ok: false,
            error: "Restore authorization is missing or expired.",
        });
        expect(runRestore).toHaveBeenCalledTimes(1);
    });

    it("requires native confirmation before replacing protected state", async () => {
        const { controller, dialog, runRestore } = createHarness();
        dialog.showMessageBox.mockResolvedValue({ response: 0 });
        controller.issueRestoreCapability("/safe/backup.zip", 7);

        await expect(controller.restoreDatabaseBackup("main-issued-token", 7)).resolves.toEqual({
            ok: false,
            canceled: true,
            error: "Database restore was canceled.",
        });
        expect(dialog.showMessageBox).toHaveBeenCalledWith(
            { id: "main-window" },
            expect.objectContaining({
                type: "warning",
                message: "Replace the current database and identity?",
                buttons: ["Cancel", "Restore backup"],
                defaultId: 0,
                cancelId: 0,
            })
        );
        expect(runRestore).not.toHaveBeenCalled();
    });

    it("turns a native picker selection into an opaque capability", async () => {
        const { controller, dialog, runRestore } = createHarness();
        dialog.showOpenDialog.mockResolvedValue({
            canceled: false,
            filePaths: ["/chosen/backup.zip"],
        });

        await expect(controller.pickDatabaseBackup(7)).resolves.toBe("main-issued-token");
        expect(dialog.showOpenDialog).toHaveBeenCalledWith(
            { id: "main-window" },
            expect.objectContaining({ properties: ["openFile"] })
        );
        await expect(controller.restoreDatabaseBackup("main-issued-token", 7)).resolves.toEqual({ ok: true });
        expect(runRestore).toHaveBeenCalledWith("/chosen/backup.zip");
    });
});
