# SPDX-License-Identifier: 0BSD

import asyncio
import hashlib
import hmac
import json
import secrets
from unittest.mock import AsyncMock, MagicMock, patch

import bcrypt
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from aiohttp_session import setup as setup_session
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from meshchatnext.meshchat import _hash_auth_bootstrap_password
from meshchatnext.src.backend.config_manager import ConfigManager
from meshchatnext.src.backend.http.middleware import create_auth_middleware
from tests.backend.conftest import extend_meshchat_middlewares, fetch_api_csrf_headers


def _make_aio_app(mock_app, use_https: bool):
    mock_app.session_secret_key = secrets.token_urlsafe(32)
    mock_app.listen_host = "127.0.0.1"
    mock_app.listen_port = 8000
    mock_app.use_https = use_https
    mock_app.landlock_active = False
    routes = web.RouteTableDef()
    middlewares = mock_app._define_routes(routes)
    aio_app = web.Application()
    setup_session(aio_app, mock_app._encrypted_cookie_storage(use_https))
    extend_meshchat_middlewares(aio_app, middlewares)
    aio_app.add_routes(routes)
    return aio_app


def test_config_password_hash_roundtrip(mock_app):
    mock_app.config.auth_password_hash.set("roundtrip-test-hash")
    assert mock_app.config.auth_password_hash.get() == "roundtrip-test-hash"


def test_config_bcrypt_hash_roundtrip(mock_app):
    mock_app.config.auth_enabled.set(True)
    h = bcrypt.hashpw(b"pw", bcrypt.gensalt()).decode("utf-8")
    mock_app.config.auth_password_hash.set(h)
    assert mock_app.config.auth_password_hash.get() == h


def test_encrypted_cookie_storage_https_flags(mock_app):
    mock_app.session_secret_key = secrets.token_urlsafe(32)
    storage = mock_app._encrypted_cookie_storage(True)
    assert storage.cookie_params["secure"] is True
    assert storage.cookie_params["httponly"] is True
    assert storage.cookie_params["samesite"] == "Lax"


def test_encrypted_cookie_storage_http_flags(mock_app):
    mock_app.session_secret_key = secrets.token_urlsafe(32)
    storage = mock_app._encrypted_cookie_storage(False)
    assert storage.cookie_params["secure"] is False


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_login_sets_cookie_and_allows_protected_api(mock_app):
    mock_app.config.auth_enabled.set(True)
    pw = b"integration-test-password-ok"
    stored_hash = bcrypt.hashpw(pw, bcrypt.gensalt()).decode("utf-8")
    mock_app.config.auth_password_hash.set(stored_hash)
    assert isinstance(mock_app.current_context.config, ConfigManager)
    assert mock_app.config.auth_password_hash.get() == stored_hash
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        headers = await fetch_api_csrf_headers(client)
        login = await client.post(
            "/api/v1/auth/login",
            json={"password": pw.decode("utf-8")},
            headers=headers,
        )
        assert login.status == 200
        set_cookie = login.headers.get("Set-Cookie", "")
        assert "HttpOnly" in set_cookie
        assert "SameSite=Lax" in set_cookie
        assert "Secure" not in set_cookie

        backups = await client.get("/api/v1/database/backups")
        assert backups.status == 200
        body = await backups.json()
        assert "backups" in body


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_bootstrap_password_blocks_setup_and_preserves_export(mock_app):
    password = "cluster-secret-password"
    mock_app._auth_bootstrap_password_hash = _hash_auth_bootstrap_password(password)
    mock_app.config.auth_password_hash.set(None)
    mock_app._apply_auth_bootstrap_runtime()
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        headers = await fetch_api_csrf_headers(client)
        setup = await client.post(
            "/api/v1/auth/setup",
            json={"password": "attacker-selected-password"},
            headers=headers,
        )
        assert setup.status == 403

        export = await client.post(
            "/api/v1/identity/backup/base32",
            headers=headers,
        )
        assert export.status == 401

        login = await client.post(
            "/api/v1/auth/login",
            json={"password": password},
            headers=headers,
        )
        assert login.status == 200

        headers = await fetch_api_csrf_headers(client)
        export = await client.post(
            "/api/v1/identity/backup/base32",
            headers=headers,
        )
        assert export.status == 200
        assert (await export.json())["identity_base32"]


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_ws_returns_401_without_session_when_auth_enabled(mock_app):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(
        bcrypt.hashpw(b"x", bcrypt.gensalt()).decode("utf-8"),
    )
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        r = await client.get("/ws")
        assert r.status == 401


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_logout_clears_session_for_protected_api(mock_app):
    mock_app.config.auth_enabled.set(True)
    pw = b"logout-test-password-ok"
    mock_app.config.auth_password_hash.set(
        bcrypt.hashpw(pw, bcrypt.gensalt()).decode("utf-8"),
    )
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        headers = await fetch_api_csrf_headers(client)
        login = await client.post(
            "/api/v1/auth/login",
            json={"password": pw.decode("utf-8")},
            headers=headers,
        )
        copied_session_cookie = login.cookies["AIOHTTP_SESSION"].value
        assert (await client.get("/api/v1/database/backups")).status == 200

        control_ws = MagicMock(spec=["close"])
        control_ws.close = AsyncMock()
        audio_ws = MagicMock(spec=["close"])
        audio_ws.close = AsyncMock()
        mock_app.websocket_clients.append(control_ws)
        audio_bridge = MagicMock()
        audio_bridge.clients = {audio_ws}
        audio_bridge.detach_client.side_effect = audio_bridge.clients.discard
        mock_app.web_audio_bridge = audio_bridge

        previous_epoch = mock_app._current_auth_session_epoch()
        headers = await fetch_api_csrf_headers(client)
        out = await client.post("/api/v1/auth/logout", headers=headers)
        assert out.status == 200
        assert mock_app._current_auth_session_epoch() == previous_epoch + 1

        assert (await client.get("/api/v1/database/backups")).status == 401
        copied_cookie_headers = {
            "Cookie": f"AIOHTTP_SESSION={copied_session_cookie}",
        }
        replay = await client.get(
            "/api/v1/database/backups",
            headers=copied_cookie_headers,
        )
        assert replay.status == 401
        status = await client.get("/api/v1/auth/status", headers=copied_cookie_headers)
        assert (await status.json())["authenticated"] is False

        assert control_ws not in mock_app.websocket_clients
        assert audio_ws not in audio_bridge.clients
        control_ws.close.assert_awaited_once()
        audio_ws.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_unauthenticated_logout_does_not_rotate_epoch(mock_app):
    mock_app.config.auth_enabled.set(True)
    aio_app = _make_aio_app(mock_app, use_https=False)
    previous_epoch = mock_app._current_auth_session_epoch()

    async with TestClient(TestServer(aio_app)) as client:
        headers = await fetch_api_csrf_headers(client)
        out = await client.post("/api/v1/auth/logout", headers=headers)

    assert out.status == 200
    assert mock_app._current_auth_session_epoch() == previous_epoch


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_auth_login_invalid_json_returns_400(mock_app):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(
        bcrypt.hashpw(b"x", bcrypt.gensalt()).decode("utf-8"),
    )
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        headers = await fetch_api_csrf_headers(client)
        r = await client.post(
            "/api/v1/auth/login",
            data="{not-json",
            headers={**headers, "Content-Type": "application/json"},
        )
        assert r.status == 400
        body = await r.json()
        assert "error" in body


@settings(
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
    deadline=None,
)
@given(body=st.binary(min_size=0, max_size=12000))
@pytest.mark.usefixtures("require_loopback_tcp")
def test_auth_login_fuzz_never_500(mock_app, body):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(
        bcrypt.hashpw(b"fixed", bcrypt.gensalt()).decode("utf-8"),
    )
    aio_app = _make_aio_app(mock_app, use_https=False)

    async def run():
        async with TestClient(TestServer(aio_app)) as client:
            headers = await fetch_api_csrf_headers(client)
            r = await client.post(
                "/api/v1/auth/login",
                data=body,
                headers={**headers, "Content-Type": "application/json"},
            )
            assert r.status != 500

    asyncio.run(run())


def test_reset_password_clears_hash_when_set(mock_app):
    mock_app.config.auth_enabled.set(True)
    h = bcrypt.hashpw(b"old-password", bcrypt.gensalt()).decode("utf-8")
    mock_app.config.auth_password_hash.set(h)
    assert mock_app.reset_password() is True
    assert mock_app.config.auth_password_hash.get() is None


def test_reset_password_no_op_when_no_hash(mock_app):
    mock_app.config.auth_password_hash.set(None)
    assert mock_app.reset_password() is False
    assert mock_app.config.auth_password_hash.get() is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_reset_password_exposes_setup_screen(mock_app):
    mock_app.config.auth_enabled.set(True)
    h = bcrypt.hashpw(b"old-password", bcrypt.gensalt()).decode("utf-8")
    mock_app.config.auth_password_hash.set(h)
    assert mock_app.reset_password() is True

    aio_app = _make_aio_app(mock_app, use_https=False)
    async with TestClient(TestServer(aio_app)) as client:
        status = await client.get("/api/v1/auth/status")
        assert status.status == 200
        body = await status.json()
        assert body["password_set"] is False


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_auth_setup_allows_direct_loopback_without_token(mock_app):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(None)
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        headers = await fetch_api_csrf_headers(client)
        response = await client.post(
            "/api/v1/auth/setup",
            json={"password": "local-setup-password"},
            headers=headers,
        )
        assert response.status == 200
        stored = mock_app.config.auth_password_hash.get()
        assert bcrypt.checkpw(b"local-setup-password", stored.encode("utf-8"))
        assert (await client.get("/api/v1/database/backups")).status == 200


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
@pytest.mark.parametrize(
    "forwarding_header",
    ("Forwarded", "Via", "X-Forwarded-For", "X-Forwarded-Proto", "X-Real-IP"),
)
async def test_auth_setup_requires_token_for_forwarded_request(
    mock_app,
    forwarding_header,
):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(None)
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        status = await client.get(
            "/api/v1/auth/status",
            headers={forwarding_header: "203.0.113.10"},
        )
        assert status.status == 200
        assert (await status.json())["setup_token_required"] is True

        headers = await fetch_api_csrf_headers(client)
        headers[forwarding_header] = "203.0.113.10"
        rejected = await client.post(
            "/api/v1/auth/setup",
            json={"password": "proxy-attacker-password"},
            headers=headers,
        )
        assert rejected.status == 403
        assert mock_app.config.auth_password_hash.get() is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_auth_setup_requires_single_use_token_on_public_bind(mock_app):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(None)
    aio_app = _make_aio_app(mock_app, use_https=False)
    mock_app.listen_host = "0.0.0.0"

    async with TestClient(TestServer(aio_app)) as client:
        status = await client.get("/api/v1/auth/status")
        assert status.status == 200
        status_body = await status.json()
        assert status_body["setup_token_required"] is True
        assert "setup_token" not in status_body
        setup_token = mock_app._auth_setup_token
        assert setup_token is not None

        headers = await fetch_api_csrf_headers(client)
        missing = await client.post(
            "/api/v1/auth/setup",
            json={"password": "remote-setup-password"},
            headers=headers,
        )
        assert missing.status == 403
        assert mock_app.config.auth_password_hash.get() is None

        headers = await fetch_api_csrf_headers(client)
        accepted = await client.post(
            "/api/v1/auth/setup",
            json={
                "password": "remote-setup-password",
                "setup_token": setup_token,
            },
            headers=headers,
        )
        assert accepted.status == 200
        assert mock_app._auth_setup_token is None
        assert (await client.get("/api/v1/database/backups")).status == 200

        mock_app.config.auth_password_hash.set(None)
        headers = await fetch_api_csrf_headers(client)
        replayed = await client.post(
            "/api/v1/auth/setup",
            json={
                "password": "attacker-password",
                "setup_token": setup_token,
            },
            headers=headers,
        )
        assert replayed.status == 403
        assert mock_app.config.auth_password_hash.get() is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("require_loopback_tcp")
async def test_auth_rejects_api_paths_that_end_with_static_extensions(mock_app):
    """Unauthenticated /api/v1 paths must 401 even when the URL looks like a static file.

    Plugin assets are /api/v1/plugins/{id}/asset/{path} and commonly end in
    .js/.json/.wasm. Those suffixes are public only for non-API static files.
    """
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set(
        bcrypt.hashpw(b"x", bcrypt.gensalt()).decode("utf-8"),
    )
    aio_app = _make_aio_app(mock_app, use_https=False)

    async with TestClient(TestServer(aio_app)) as client:
        config = await client.get("/api/v1/config")
        assert config.status == 401

        disguised = await client.get("/api/v1/config.json")
        assert disguised.status == 401, (
            f"expected 401 for disguised API path, got {disguised.status}"
        )

        plugin_js = await client.get(
            "/api/v1/plugins/com.meshchatnext.mcx-hello/asset/frontend/main.js",
        )
        assert plugin_js.status == 401, (
            f"expected 401 for plugin JS asset, got {plugin_js.status}"
        )

        plugin_wasm = await client.get(
            "/api/v1/plugins/com.meshchatnext.mcx-hello/asset/backend/main.wasm",
        )
        assert plugin_wasm.status == 401, (
            f"expected 401 for plugin wasm asset, got {plugin_wasm.status}"
        )

        status_prefix = await client.get("/api/v1/status.json")
        assert status_prefix.status == 401, (
            f"expected 401 for status prefix disguise, got {status_prefix.status}"
        )

        # Do not GET /manifest.json here. That route uses FileResponse, which
        # calls loop.run_in_executor. mock_app patches threading.Thread so the
        # executor never runs and the client hangs until TimeoutError.
        # A missing static asset is enough: middleware must not 401 it.
        static_js = await client.get("/assets/does-not-exist.js")
        assert static_js.status != 401, (
            f"expected static non-API path to skip auth, got {static_js.status}"
        )


@pytest.mark.asyncio
async def test_auth_middleware_does_not_treat_api_static_suffixes_as_public():
    """Reference: password auth still applies when an API path ends in .js/.json/.wasm."""
    app = MagicMock()
    app.auth_enabled = True
    app.current_context = MagicMock(running=True)
    app.identity.hash.hex.return_value = "aa" * 16
    app._startup_stage = "ok"

    handler = AsyncMock(return_value=web.Response(status=200, text="ok"))
    mw = create_auth_middleware(app)
    empty_session = AsyncMock(return_value={})

    async def call(path):
        request = MagicMock()
        request.path = path
        with patch(
            "meshchatnext.src.backend.http.middleware.get_session",
            empty_session,
        ):
            return await mw(request, handler)

    for path in (
        "/api/v1/config.json",
        "/api/v1/status.json",
        "/api/v1/plugins/com.meshchatnext.mcx-hello/asset/frontend/main.js",
        "/api/v1/plugins/com.meshchatnext.mcx-hello/asset/backend/main.wasm",
    ):
        handler.reset_mock()
        resp = await call(path)
        assert resp.status == 401, f"{path} expected 401, got {resp.status}"
        handler.assert_not_awaited()

    handler.reset_mock()
    public = await call("/manifest.json")
    assert public.status == 200
    handler.assert_awaited_once()


@pytest.mark.asyncio
async def test_android_capability_precedes_every_public_and_auth_bypass():
    app = MagicMock()
    app.android_api_token = "a" * 43
    app.shell_tls_pin = "e" * 64
    app.auth_enabled = False
    app.current_context = MagicMock(running=True)
    app._startup_stage = "ok"

    handler = AsyncMock(return_value=web.Response(status=200, text="ok"))
    middleware = create_auth_middleware(app)

    async def call(path, *, headers=None, cookies=None):
        request = MagicMock()
        request.path = path
        request.method = "GET"
        request.query = {}
        request.headers = headers or {}
        request.cookies = cookies or {}
        return await middleware(request, handler)

    for path in (
        "/api/v1/status",
        "/api/v1/auth/csrf",
        "/api/v1/identity/backup/base32",
        "/api/v1/lxmf/send",
        "/ws",
    ):
        handler.reset_mock()
        response = await call(path)
        assert response.status == 401
        handler.assert_not_awaited()

    handler.reset_mock()
    response = await call(
        "/api/v1/identity/backup/base32",
        headers={"X-Meshchat-Android-Token": "a" * 43},
    )
    assert response.status == 200
    handler.assert_awaited_once()

    handler.reset_mock()
    nonce = "b" * 43
    request = MagicMock()
    request.path = "/.well-known/meshchat-android-auth"
    request.method = "GET"
    request.query = {"nonce": nonce}
    request.headers = {}
    request.cookies = {}
    response = await middleware(request, handler)
    assert response.status == 200
    assert (
        json.loads(response.text)["tls_proof"]
        == hmac.digest(
            app.android_api_token.encode("ascii"),
            f"{nonce}:{app.shell_tls_pin}".encode("ascii"),
            "sha256",
        ).hex()
    )
    assert (
        json.loads(response.text)["proof"]
        == hmac.new(
            ("a" * 43).encode("ascii"),
            nonce.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
    )
    handler.assert_not_awaited()

    handler.reset_mock()
    response = await call(
        "/ws",
        cookies={"__Host-meshchat_android_token": "a" * 43},
    )
    assert response.status == 200
    handler.assert_awaited_once()

    app.android_api_token = None
    handler.reset_mock()
    response = await call("/api/v1/identity/backup/base32")
    assert response.status == 200
    handler.assert_awaited_once()


@pytest.mark.asyncio
async def test_debug_emulator_probe_requires_bound_proof_and_protected_status(tmp_path):
    import ssl

    from meshchatnext.src.ssl_self_signed import generate_ssl_certificate
    from scripts.android.emulator_backend import emulator_api

    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    generate_ssl_certificate(str(cert), str(key))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    backend = MagicMock()
    backend.android_api_token = secrets.token_urlsafe(32)
    backend.shell_tls_pin = hashlib.sha256(
        ssl.PEM_cert_to_DER_cert(cert.read_text())
    ).hexdigest()
    received = []

    @web.middleware
    async def observe(request, handler):
        response = await handler(request)
        received.append(
            (
                request.path,
                "X-Meshchat-Android-Token" in request.headers,
                response.status,
            )
        )
        return response

    async def status(request):
        return web.json_response({"status": "ok", "network_ready": True})

    app = web.Application(middlewares=[observe, create_auth_middleware(backend)])
    app.router.add_get("/api/v1/status", status)

    def adb(*args):
        if args == ("shell", "getprop", "ro.kernel.qemu"):
            return b"1"
        assert args == (
            "exec-out",
            "run-as",
            "com.haadkoe.meshchatnext",
            "cat",
            "no_backup/local_backend_api_token",
        )
        return backend.android_api_token.encode("ascii")

    server = TestServer(app, host="127.0.0.1")
    await server.start_server(ssl=context)
    try:
        api = await asyncio.to_thread(
            emulator_api, adb, "emulator-5554", "com.haadkoe.meshchatnext", server.port
        )
        assert (await asyncio.to_thread(api, "status"))["network_ready"]
        assert received == [
            ("/.well-known/meshchat-android-auth", False, 200),
            ("/api/v1/status", False, 401),
            ("/api/v1/status", True, 200),
        ]
        received.clear()
        backend.shell_tls_pin = "0" * 64
        with pytest.raises(RuntimeError, match="ownership proof rejected"):
            await asyncio.to_thread(api, "status")
        assert received == [("/.well-known/meshchat-android-auth", False, 200)]
    finally:
        await server.close()
