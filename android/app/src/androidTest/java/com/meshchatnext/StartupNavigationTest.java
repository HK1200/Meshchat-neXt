package com.meshchatnext;

import android.content.Intent;
import android.net.Uri;
import android.os.SystemClock;
import android.view.View;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.filters.SdkSuppress;
import androidx.test.platform.app.InstrumentationRegistry;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.util.Collections;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

/** Exercise a real late WebView error after the complete interface renders. */
@RunWith(AndroidJUnit4.class)
@SdkSuppress(minSdkVersion = 26)
public class StartupNavigationTest {
    private static boolean interfaceReady(ActivityScenario<MainActivity> scenario) throws Exception {
        AtomicBoolean ready = new AtomicBoolean();
        CountDownLatch answered = new CountDownLatch(1);
        scenario.onActivity(activity -> {
            WebView view = activity.findViewById(R.id.webView);
            if (view.getVisibility() != View.VISIBLE || view.getProgress() != 100) { answered.countDown(); return; }
            view.evaluateJavascript("document.readyState === 'complete' && !!document.getElementById('app') && document.getElementById('app').textContent.includes('Meshchat neXt')", value -> {
                ready.set("true".equals(value)); answered.countDown();
            });
        });
        assertTrue("WebView did not answer the readiness query", answered.await(10, TimeUnit.SECONDS));
        return ready.get();
    }

    @Test public void lateConnectionErrorDoesNotBlankTheRenderedInterface() throws Exception {
        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse("meshchatnext://app/messages"));
        intent.setClass(InstrumentationRegistry.getInstrumentation().getTargetContext(), MainActivity.class);
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(intent)) {
            long deadline = SystemClock.elapsedRealtime() + 120000;
            boolean ready = false;
            while (SystemClock.elapsedRealtime() < deadline && !(ready = interfaceReady(scenario))) {
                SystemClock.sleep(250);
            }
            assertTrue("The real interface must render before injecting a retired error", ready);
            // Obtain an actual WebView error instead of constructing an SDK
            // abstract class. Only an unused loopback port is contacted.
            AtomicReference<WebResourceError> capturedError = new AtomicReference<>();
            AtomicReference<WebView> failingView = new AtomicReference<>();
            CountDownLatch failed = new CountDownLatch(1);
            final int closedPort;
            try (ServerSocket socket = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
                closedPort = socket.getLocalPort();
            }
            scenario.onActivity(activity -> {
                WebView probe = new WebView(activity);
                failingView.set(probe);
                probe.setWebViewClient(new WebViewClient() {
                    @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                        if (request.isForMainFrame()) { capturedError.set(error); failed.countDown(); }
                    }
                });
                probe.loadUrl("https://127.0.0.1:" + closedPort + "/");
            });
            assertTrue("The loopback failure must produce a genuine WebView error", failed.await(15, TimeUnit.SECONDS));
            assertNotNull(capturedError.get());
            AtomicReference<String> before = new AtomicReference<>();
            scenario.onActivity(activity -> {
                WebView view = activity.findViewById(R.id.webView);
                before.set(view.getUrl());
                WebResourceRequest retiredRequest = new WebResourceRequest() {
                    public Uri getUrl() { return Uri.parse(RemoteBackendUrl.LOCAL_BACKEND_URL + "/"); }
                    public boolean isForMainFrame() { return true; }
                    public boolean isRedirect() { return false; }
                    public boolean hasGesture() { return false; }
                    public String getMethod() { return "GET"; }
                    public Map<String, String> getRequestHeaders() { return Collections.emptyMap(); }
                };
                view.getWebViewClient().onReceivedError(view, retiredRequest, capturedError.get());
                failingView.get().destroy();
            });
            SystemClock.sleep(500);
            AtomicReference<String> after = new AtomicReference<>();
            scenario.onActivity(activity -> after.set(((WebView) activity.findViewById(R.id.webView)).getUrl()));
            assertEquals("A retired startup error must not replace the working page", before.get(), after.get());
            assertTrue("The rendered interface must remain available", interfaceReady(scenario));
        }
    }
}
