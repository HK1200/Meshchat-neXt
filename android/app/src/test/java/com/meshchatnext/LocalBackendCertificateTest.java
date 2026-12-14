package com.meshchatnext;

import java.io.File;
import java.io.FileInputStream;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.X509Certificate;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;

import okhttp3.Request;
import okhttp3.Response;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import static org.junit.Assert.*;

/** Real TLS with an ephemeral, self-signed backend and no installed trust root. */
public class LocalBackendCertificateTest {
    @Rule public final TemporaryFolder temp = new TemporaryFolder();

    @Test public void challengeGetsTheValidatedLeafWithoutAuthorizingIt() throws Exception {
        File store = new File(temp.getRoot(), "fixture.p12");
        File tool = new File(System.getProperty("java.home"), "bin/keytool");
        String password = java.util.UUID.randomUUID().toString();
        Process generate = new ProcessBuilder(tool.getPath(), "-genkeypair",
            "-keystore", store.getPath(), "-storetype", "PKCS12", "-alias", "fixture",
            "-keyalg", "RSA", "-validity", "1", "-storepass", password,
            "-dname", "CN=localhost,O=Meshchat neXt", "-ext", "SAN=ip:127.0.0.1").start();
        assertTrue(generate.waitFor(30, TimeUnit.SECONDS));
        assertEquals(0, generate.exitValue());
        KeyStore keys = KeyStore.getInstance("PKCS12");
        try (FileInputStream input = new FileInputStream(store)) {
            keys.load(input, password.toCharArray());
        }
        KeyManagerFactory km = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        km.init(keys, password.toCharArray());
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(km.getKeyManagers(), null, null);
        try (SSLServerSocket server = (SSLServerSocket) context.getServerSocketFactory()
                .createServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
            FutureTask<Void> reply = new FutureTask<>(() -> {
                try (SSLSocket socket = (SSLSocket) server.accept()) {
                    socket.setSoTimeout(5000);
                    java.io.BufferedReader reader = new java.io.BufferedReader(
                        new java.io.InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
                    while (!reader.readLine().isEmpty()) { /* Read the fixture GET. */ }
                    socket.getOutputStream().write(
                        "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}"
                            .getBytes(StandardCharsets.US_ASCII));
                }
                return null;
            });
            new Thread(reply, "fixture-local-tls").start();
            AtomicReference<X509Certificate> leaf = new AtomicReference<>();
            Request request = new Request.Builder().url("https://127.0.0.1:" + server.getLocalPort()).build();
            try (Response response = LocalhostTrustOkHttpClient.ownershipProbe(leaf).newCall(request).execute()) {
                assertEquals(200, response.code());
                assertEquals(keys.getCertificate("fixture"), leaf.get());
                assertFalse(LocalBackendAuth.trustLocalCertificate(leaf.get()));
            }
            reply.get(5, TimeUnit.SECONDS);
        }
    }
}
