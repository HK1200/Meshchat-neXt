package com.meshchatnext;

import android.content.Context;
import android.util.Base64;
import android.webkit.CookieManager;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import okhttp3.Request;
import okhttp3.Response;
import org.json.JSONObject;

/** App-private capability for the Android loopback backend. */
final class LocalBackendAuth {
    static final String HEADER_NAME = "X-Meshchat-Android-Token";
    static final String COOKIE_NAME = "__Host-meshchat_android_token";
    private static final String LOCAL_BACKEND_ORIGIN = "https://127.0.0.1:8012";
    private static final String TOKEN_FILE_NAME = "local_backend_api_token";
    private static final SecureRandom RANDOM = new SecureRandom();
    private static String cachedToken;
    private static byte[] pinnedCertificateSha256;

    private LocalBackendAuth() {
    }

    static synchronized String getOrCreateToken(Context context) {
        if (isValidToken(cachedToken)) {
            return cachedToken;
        }

        Context app = context.getApplicationContext();
        File tokenFile = new File(app.getNoBackupFilesDir(), TOKEN_FILE_NAME);
        String existing = readToken(tokenFile);
        if (isValidToken(existing)) {
            cachedToken = existing;
            return existing;
        }

        byte[] random = new byte[32];
        RANDOM.nextBytes(random);
        String generated = Base64.encodeToString(
            random,
            Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING
        );
        writeToken(tokenFile, generated);
        cachedToken = generated;
        return generated;
    }

    private static void installWebViewCookie(Context context) {
        String token = getOrCreateToken(context);
        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setCookie(
            LOCAL_BACKEND_ORIGIN,
            COOKIE_NAME + "=" + token + "; Path=/; Secure; HttpOnly; SameSite=Strict"
        );
        cookies.flush();
    }

    static boolean authorizeWebViewIfBackendReady(Context context) {
        String token = getOrCreateToken(context);
        byte[] nonceBytes = new byte[32];
        RANDOM.nextBytes(nonceBytes);
        String nonce = Base64.encodeToString(
            nonceBytes,
            Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING
        );
        Request request = new Request.Builder()
            .url(LOCAL_BACKEND_ORIGIN + "/.well-known/meshchat-android-auth?nonce=" + nonce)
            .build();
        try (
            Response response = LocalhostTrustOkHttpClient.get().newBuilder()
                .callTimeout(3, java.util.concurrent.TimeUnit.SECONDS)
                .build().newCall(request).execute()
        ) {
            if (!response.isSuccessful() || response.body() == null) {
                return false;
            }
            if (response.handshake() == null || response.handshake().peerCertificates().isEmpty()) {
                return false;
            }
            X509Certificate leaf = (X509Certificate) response.handshake().peerCertificates().get(0);
            String pin = hex(sha256(leaf.getEncoded()));
            String proof = new JSONObject(response.peekBody(4096).string()).optString("tls_proof", "");
            String expected = hmacHex(token, nonce + ":" + pin);
            if (!MessageDigest.isEqual(
                expected.getBytes(StandardCharsets.US_ASCII),
                proof.getBytes(StandardCharsets.US_ASCII)
            )) {
                return false;
            }
            pinCertificate(leaf);
            installWebViewCookie(context);
            return true;
        } catch (Exception error) {
            return false;
        }
    }

    static Request.Builder authorize(Context context, Request.Builder request) {
        synchronized (LocalBackendAuth.class) {
            if (pinnedCertificateSha256 == null) {
                throw new IllegalStateException("Local backend identity is not established");
            }
        }
        return request.header(HEADER_NAME, getOrCreateToken(context));
    }

    static synchronized boolean trustLocalCertificate(X509Certificate certificate) {
        if (pinnedCertificateSha256 == null) {
            // The nonce/HMAC ownership probe establishes the first pin without
            // sending the capability to the candidate listener.
            return true;
        }
        return certificateMatchesPin(certificate);
    }

    static synchronized boolean isAuthorizedLocalCertificate(
        android.net.http.SslCertificate certificate
    ) {
        if (certificate == null || pinnedCertificateSha256 == null) {
            return false;
        }
        android.os.Bundle state = android.net.http.SslCertificate.saveState(certificate);
        byte[] encoded = state != null ? state.getByteArray("x509-certificate") : null;
        if (encoded == null) {
            return false;
        }
        return MessageDigest.isEqual(pinnedCertificateSha256, sha256(encoded));
    }

    private static boolean isValidToken(String token) {
        return token != null && token.matches("[A-Za-z0-9_-]{43}");
    }

    private static String hmacHex(String token, String nonce) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(token.getBytes(StandardCharsets.US_ASCII), "HmacSHA256"));
        return hex(mac.doFinal(nonce.getBytes(StandardCharsets.US_ASCII)));
    }

    private static String hex(byte[] digest) {
        StringBuilder hex = new StringBuilder(digest.length * 2);
        for (byte value : digest) {
            hex.append(String.format(java.util.Locale.ROOT, "%02x", value & 0xff));
        }
        return hex.toString();
    }

    private static synchronized void pinCertificate(X509Certificate certificate)
            throws Exception {
        pinnedCertificateSha256 = sha256(certificate.getEncoded());
    }

    private static boolean certificateMatchesPin(X509Certificate certificate) {
        try {
            return MessageDigest.isEqual(
                pinnedCertificateSha256,
                sha256(certificate.getEncoded())
            );
        } catch (Exception error) {
            return false;
        }
    }

    private static byte[] sha256(byte[] value) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(value);
        } catch (Exception impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    private static String readToken(File tokenFile) {
        if (!tokenFile.isFile()) {
            return null;
        }
        try (
            BufferedReader reader = new BufferedReader(
                new InputStreamReader(new FileInputStream(tokenFile), StandardCharsets.US_ASCII)
            )
        ) {
            return reader.readLine();
        } catch (Exception error) {
            return null;
        }
    }

    private static void writeToken(File tokenFile, String token) {
        try (FileOutputStream output = new FileOutputStream(tokenFile, false)) {
            output.write(token.getBytes(StandardCharsets.US_ASCII));
            output.getFD().sync();
        } catch (Exception error) {
            throw new IllegalStateException("Could not create local backend authorization", error);
        }
    }
}
