package com.meshchatnext;

import android.app.Notification;
import android.app.Service;
import android.content.Intent;
import android.content.Context;
import android.util.Log;
import com.chaquo.python.Python;
import java.io.File;
import java.util.concurrent.atomic.AtomicBoolean;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

import androidx.annotation.Nullable;

public class MeshChatForegroundService extends Service {
    private static final int FG_NOTIFICATION_ID = AppBackgroundNotification.ID;
    private final android.os.Handler statusHandler = new android.os.Handler(android.os.Looper.getMainLooper());
    private boolean refreshingStatus;
    private final AtomicBoolean restoringBackend = new AtomicBoolean();
    private volatile int restoreFailures;
    private volatile boolean destroyed;
    private static final int MAX_RESTORE_ATTEMPTS = 3;

    private final Runnable refreshStatus = new Runnable() {
        @Override public void run() {
            getSystemService(android.app.NotificationManager.class).notify(FG_NOTIFICATION_ID, buildForegroundNotification());
            AppBackgroundNotification.sync(MeshChatForegroundService.this);
            restoreLocalBackend();
            statusHandler.postDelayed(this, 30000);
        }
    };

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notification notification = buildForegroundNotification();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                FG_NOTIFICATION_ID,
                notification,
                // Keep external mesh links alive; this is not a bounded data-sync job.
                // The manifest already declares connectedDevice and its prerequisites.
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
            );
        } else {
            startForeground(FG_NOTIFICATION_ID, notification);
        }
        AppBackgroundNotification.sync(this);
        restoreLocalBackend();
        if (!refreshingStatus) {
            refreshingStatus = true;
            statusHandler.postDelayed(refreshStatus, 30000);
        }
        return START_STICKY;
    }

    /** START_STICKY can recreate this service without ever opening MainActivity. */
    private void restoreLocalBackend() {
        if (destroyed || restoreFailures >= MAX_RESTORE_ATTEMPTS || restoringBackend.get()) return;
        Context app = getApplicationContext();
        String remote = app.getSharedPreferences(MainActivity.SHELL_PREFS, MODE_PRIVATE)
            .getString(MainActivity.PREF_REMOTE_BACKEND_URL, null);
        if (remote != null && !remote.trim().isEmpty()) return;
        // Recovery must not choose storage, run a pending user migration, or
        // silently create a fresh identity when external storage is unavailable.
        if (AndroidStorageManager.isPendingCopyToExternal(app)) return;
        if (AndroidStorageManager.MODE_EXTERNAL.equals(AndroidStorageManager.resolveActiveMode(app))
                && !AndroidStorageManager.externalStorageAvailable(app)) return;
        File base = AndroidStorageManager.resolveActiveBaseDir(app);
        if (!new File(base, "meshchatnext/storage/identity").isFile()) return;
        if (!restoringBackend.compareAndSet(false, true)) return;
        new Thread(() -> {
            try {
                // PyApplication initializes Python in a process restored by Android.
                // background=true keeps a live Activity's radio bridges intact.
                Python.getInstance().getModule("meshchat_wrapper").callAttr(
                    "start_server",
                    MainActivity.SERVER_PORT,
                    base.getAbsolutePath(),
                    app,
                    true,
                    LocalBackendAuth.getOrCreateToken(app)
                );
            } catch (Exception failure) {
                restoreFailures++;
                // Stack traces may contain profile paths; keep the status log bounded.
                Log.e("Meshchat neXt", "Background backend recovery failed ("
                    + failure.getClass().getSimpleName() + ")");
            } finally {
                restoringBackend.set(false);
            }
        }, "meshchat-backend-recovery").start();
    }

    @Override
    public void onTimeout(int startId, int foregroundServiceType) {
        // Android 15+ requires a timed-out service to stop promptly.
        AppBackgroundNotification.leaveForeground(this);
        stopSelf();
    }

    private Notification buildForegroundNotification() {
        return AppBackgroundNotification.build(this);
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onDestroy() {
        destroyed = true;
        statusHandler.removeCallbacks(refreshStatus);
        AppBackgroundNotification.leaveForeground(this);
        AppBackgroundNotification.sync(this);
        super.onDestroy();
    }
}
