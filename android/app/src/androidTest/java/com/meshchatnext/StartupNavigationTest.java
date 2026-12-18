package com.meshchatnext;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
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
import static androidx.test.espresso.Espresso.onView;
import static androidx.test.espresso.action.ViewActions.click;
import static androidx.test.espresso.action.ViewActions.closeSoftKeyboard;
import static androidx.test.espresso.action.ViewActions.replaceText;
import static androidx.test.espresso.assertion.ViewAssertions.matches;
import static androidx.test.espresso.matcher.RootMatchers.isDialog;
import static androidx.test.espresso.matcher.ViewMatchers.isDisplayed;
import static androidx.test.espresso.matcher.ViewMatchers.withHint;
import static androidx.test.espresso.matcher.ViewMatchers.withText;
import static org.junit.Assert.*;

/** Exercise cold-start document readiness and late WebView errors. */
@RunWith(AndroidJUnit4.class)
@SdkSuppress(minSdkVersion = 26)
public class StartupNavigationTest {
    private static boolean interfaceReady(ActivityScenario<MainActivity> scenario) throws Exception {
        AtomicBoolean ready = new AtomicBoolean();
        CountDownLatch answered = new CountDownLatch(1);
        scenario.onActivity(activity -> {
            WebView view = activity.findViewById(R.id.webView);
            if (view.getVisibility() != View.VISIBLE || view.getProgress() != 100) { answered.countDown(); return; }
            view.evaluateJavascript("document.readyState === 'complete' && !!document.getElementById('app') && (document.getElementById('app').textContent.includes('Meshchat neXt') || document.getElementById('app').textContent.includes('Conversations'))", value -> {
                ready.set("true".equals(value)); answered.countDown();
            });
        });
        assertTrue("WebView did not answer the readiness query", answered.await(10, TimeUnit.SECONDS));
        return ready.get();
    }

    // Capture structural state before ActivityScenario closes the failed app.
    // Never include cookies, error text, page content or the actual URL.
    private static String startupState(ActivityScenario<MainActivity> scenario) {
        AtomicReference<String> state = new AtomicReference<>();
        scenario.onActivity(activity -> {
            WebView view = activity.findViewById(R.id.webView);
            state.set("local=" + RemoteBackendUrl.isLocalBackendUrl(view.getUrl())
                + ", visible=" + (view.getVisibility() == View.VISIBLE)
                + ", progress=" + view.getProgress()
                + ", errorVisible=" + (activity.findViewById(R.id.errorText).getVisibility() == View.VISIBLE));
        });
        return state.get();
    }

    @Test public void legacyRemoteRequiresExplicitMigration() {
        Context app = InstrumentationRegistry.getInstrumentation().getTargetContext();
        SharedPreferences prefs = app.getSharedPreferences(MainActivity.SHELL_PREFS, Context.MODE_PRIVATE);
        String key = MainActivity.PREF_REMOTE_BACKEND_URL;
        String legacy = "http://fixture.invalid:9337";
        assertTrue("Disposable emulator only", android.os.Build.HARDWARE.startsWith("ranchu")
            || android.os.Build.HARDWARE.startsWith("goldfish"));
        assertFalse("Requires an unconfigured emulator", prefs.contains(key));
        Map<String, ?> before = prefs.getAll();
        try {
            assertTrue(prefs.edit().putString(key, legacy).commit());
            try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
                // The migration dialog owns focus, including after the second launch.
                onView(withHint(R.string.remote_backend_https_hint)).inRoot(isDialog()).perform(replaceText(legacy), closeSoftKeyboard());
                onView(withText(R.string.remote_backend_save)).inRoot(isDialog()).perform(click());
                onView(withText(R.string.remote_backend_update_title)).inRoot(isDialog()).check(matches(isDisplayed()));
                scenario.onActivity(activity -> {
                    WebView view = activity.findViewById(R.id.webView);
                    assertNull(view.getUrl());
                });
                assertEquals(legacy, prefs.getString(key, null));
                onView(withText(android.R.string.cancel)).inRoot(isDialog()).perform(click());
            }
            assertEquals(legacy, prefs.getString(key, null));
            try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
                onView(withText(R.string.remote_backend_use_local)).inRoot(isDialog()).perform(click());
                assertFalse(prefs.contains(key));
                for (String name : before.keySet()) {
                    assertEquals(before.get(name), prefs.getAll().get(name));
                }
            }
        } finally {
            assertTrue(prefs.edit().remove(key).commit());
        }
    }

    @Test public void nonApplicationDocumentKeepsTheStartupOverlay() throws Exception {
        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse("meshchatnext://app/messages"));
        intent.setClass(InstrumentationRegistry.getInstrumentation().getTargetContext(), MainActivity.class);
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(intent)) {
            AtomicReference<WebView> document = new AtomicReference<>();
            AtomicReference<WebViewClient> client = new AtomicReference<>();
            CountDownLatch complete = new CountDownLatch(1);
            try {
                scenario.onActivity(activity -> {
                    WebView original = activity.findViewById(R.id.webView);
                    client.set(original.getWebViewClient());
                    original.setWebViewClient(new WebViewClient());
                    original.stopLoading();
                    WebView probe = new WebView(activity);
                    probe.getSettings().setJavaScriptEnabled(true);
                    document.set(probe);
                    probe.setWebViewClient(new WebViewClient() {
                        @Override public void onPageFinished(WebView view, String url) {
                            complete.countDown();
                        }
                    });
                    // Use a separate real document so an earlier canceled
                    // backend request cannot replace this controlled fixture.
                    probe.loadDataWithBaseURL(RemoteBackendUrl.LOCAL_BACKEND_URL + "/",
                        "<html><head><title>Not the application</title></head><body>Unavailable</body></html>",
                        "text/html", "UTF-8", RemoteBackendUrl.LOCAL_BACKEND_URL + "/");
                });
                assertTrue("The non-application document must actually load", complete.await(30, TimeUnit.SECONDS));
                scenario.onActivity(activity -> {
                    try {
                        java.lang.reflect.Field loaded = MainActivity.class.getDeclaredField("startupPageLoaded");
                        loaded.setAccessible(true);
                        loaded.setBoolean(activity, false);
                        java.lang.reflect.Field errorState = MainActivity.class.getDeclaredField("startupRequestHadLoadError");
                        errorState.setAccessible(true);
                        errorState.setBoolean(activity, false);
                        java.lang.reflect.Field handler = MainActivity.class.getDeclaredField("mainHandler");
                        handler.setAccessible(true);
                        ((android.os.Handler) handler.get(activity)).removeCallbacksAndMessages(null);
                        WebView probe = document.get();
                        assertEquals("The browser document must retain the backend origin",
                            RemoteBackendUrl.LOCAL_BACKEND_URL + "/", probe.getUrl());
                        activity.findViewById(R.id.webView).setVisibility(View.INVISIBLE);
                        client.get().onPageFinished(probe, probe.getUrl());
                    } catch (ReflectiveOperationException error) {
                        throw new AssertionError(error);
                    }
                });
                SystemClock.sleep(500);
                AtomicReference<Integer> visibility = new AtomicReference<>();
                scenario.onActivity(activity -> visibility.set(activity.findViewById(R.id.webView).getVisibility()));
                assertEquals("A non-application page must keep the startup overlay", Integer.valueOf(View.INVISIBLE), visibility.get());
            } finally {
                scenario.onActivity(activity -> {
                    if (client.get() != null) {
                        ((WebView) activity.findViewById(R.id.webView)).setWebViewClient(client.get());
                    }
                    if (document.get() != null) document.get().destroy();
                });
            }
        }
    }

    @Test public void validAppShellCanFinishMountingWithoutBeingReloaded() throws Exception {
        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse("meshchatnext://app/messages"));
        intent.setClass(InstrumentationRegistry.getInstrumentation().getTargetContext(), MainActivity.class);
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(intent)) {
            // Finish the real cold startup before replacing its document. A
            // stopped initial request can otherwise reach the fixture client
            // and be counted as a reload of the controlled mounting shell.
            long startupDeadline = SystemClock.elapsedRealtime() + 120000;
            boolean startupReady = false;
            while (SystemClock.elapsedRealtime() < startupDeadline && !(startupReady = interfaceReady(scenario))) {
                SystemClock.sleep(250);
            }
            if (!startupReady) fail("The real interface must render before loading the controlled mounting shell, " + startupState(scenario));
            AtomicReference<WebViewClient> client = new AtomicReference<>();
            java.util.concurrent.atomic.AtomicInteger requests = new java.util.concurrent.atomic.AtomicInteger();
            java.util.List<String> events = Collections.synchronizedList(new java.util.ArrayList<>());
            CountDownLatch documentLoaded = new CountDownLatch(1);
            final String fixtureUrl = RemoteBackendUrl.LOCAL_BACKEND_URL + "/?startup-mount-fixture";
            try {
                scenario.onActivity(activity -> {
                    try {
                        java.lang.reflect.Field loaded = MainActivity.class.getDeclaredField("startupPageLoaded");
                        loaded.setAccessible(true);
                        loaded.setBoolean(activity, false);
                        java.lang.reflect.Field errorState = MainActivity.class.getDeclaredField("startupRequestHadLoadError");
                        errorState.setAccessible(true);
                        errorState.setBoolean(activity, false);
                        java.lang.reflect.Field handler = MainActivity.class.getDeclaredField("mainHandler");
                        handler.setAccessible(true);
                        ((android.os.Handler) handler.get(activity)).removeCallbacksAndMessages(null);
                        WebView view = activity.findViewById(R.id.webView);
                        view.stopLoading();
                        client.set(view.getWebViewClient());
                        view.setWebViewClient(new WebViewClient() {
                            @Override public android.webkit.WebResourceResponse shouldInterceptRequest(
                                WebView current, WebResourceRequest request) {
                                if (request.isForMainFrame()
                                    && request.getUrl().toString().startsWith(RemoteBackendUrl.LOCAL_BACKEND_URL)) {
                                    requests.incrementAndGet();
                                    events.add(SystemClock.elapsedRealtime() + " request " + request.getUrl());
                                    byte[] html = ("<html><head><title>Mounting shell</title></head>"
                                        + "<body><div id='app'></div></body></html>")
                                        .getBytes(java.nio.charset.StandardCharsets.UTF_8);
                                    return new android.webkit.WebResourceResponse("text/html", "UTF-8",
                                        new java.io.ByteArrayInputStream(html));
                                }
                                return client.get().shouldInterceptRequest(current, request);
                            }
                            @Override public void onPageStarted(WebView current, String url, android.graphics.Bitmap icon) {
                                events.add(SystemClock.elapsedRealtime() + " started " + url);
                                client.get().onPageStarted(current, url, icon);
                            }
                            @Override public void onPageFinished(WebView current, String url) {
                                client.get().onPageFinished(current, url);
                                events.add(SystemClock.elapsedRealtime() + " finished " + url);
                                if (fixtureUrl.equals(url)) documentLoaded.countDown();
                            }
                            @Override public void onReceivedError(WebView current, WebResourceRequest request, WebResourceError error) {
                                events.add(SystemClock.elapsedRealtime() + " error " + request.getUrl());
                                client.get().onReceivedError(current, request, error);
                            }
                        });
                        view.loadUrl(fixtureUrl);
                    } catch (ReflectiveOperationException error) {
                        throw new AssertionError(error);
                    }
                });
                assertTrue("The valid empty shell must finish loading", documentLoaded.await(30, TimeUnit.SECONDS));
                scenario.onActivity(activity -> {
                    try {
                        java.lang.reflect.Method retry = MainActivity.class.getDeclaredMethod("scheduleConnectionRetry", String.class);
                        retry.setAccessible(true);
                        retry.invoke(activity, "Waiting for the private mounting fixture");
                    } catch (ReflectiveOperationException error) {
                        throw new AssertionError(error);
                    }
                });
                // Let the actual retry timer run while the shell is valid but
                // empty. Release the mount explicitly rather than racing a JS timer.
                SystemClock.sleep(1300);
                scenario.onActivity(activity -> {
                    WebView view = activity.findViewById(R.id.webView);
                    assertEquals("An empty app shell must keep the startup overlay", View.INVISIBLE, view.getVisibility());
                    assertEquals("Startup polling must not reload a valid shell: " + events, 1, requests.get());
                    view.evaluateJavascript("var content=document.createElement('main');content.textContent='Conversations';document.getElementById('app').appendChild(content);", null);
                });
                long deadline = SystemClock.elapsedRealtime() + 30000;
                boolean ready = false;
                while (SystemClock.elapsedRealtime() < deadline && !(ready = interfaceReady(scenario))) {
                    SystemClock.sleep(100);
                }
                assertTrue("The real WebView must finish the delayed app mount", ready);
                scenario.onActivity(activity -> assertEquals("The mounted fixture must remain loaded",
                    "Mounting shell", ((WebView) activity.findViewById(R.id.webView)).getTitle()));
                assertEquals("Exactly one navigation must finish the mount: " + events, 1, requests.get());
            } finally {
                android.util.Log.i("StartupFixture", "requests=" + requests.get() + " events=" + events);
                scenario.onActivity(activity -> {
                    if (client.get() != null) {
                        ((WebView) activity.findViewById(R.id.webView)).setWebViewClient(client.get());
                    }
                });
            }
        }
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
            if (!ready) fail("The real interface must render before injecting a retired error, " + startupState(scenario));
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
