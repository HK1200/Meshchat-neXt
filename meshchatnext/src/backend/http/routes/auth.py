# SPDX-License-Identifier: 0BSD
"""HTTP routes: auth."""

from __future__ import annotations

import ipaddress
import json

import bcrypt
from aiohttp import web
from aiohttp_session import get_session

from meshchatnext.src.backend.app_security_settings import (
    get_trusted_proxy_cidrs,
    load_app_security_settings,
    save_app_security_settings,
)
from meshchatnext.src.backend.constants import API_V1_PREFIX
from meshchatnext.src.backend.csrf import (
    ensure_session_csrf_token,
    rotate_session_csrf_token,
)
from meshchatnext.src.backend.database.access_attempts import (
    LOGIN_PATH,
    SETUP_PATH,
    user_agent_hash,
)
from meshchatnext.src.backend.http.errors import (
    http_bad_request,
    http_error_from_exception,
    http_forbidden,
    http_payload_too_large,
    http_unauthorized,
    http_unavailable,
)
from meshchatnext.src.backend.http.uploads import (
    PayloadTooLargeError,
    read_json_limited,
)
from meshchatnext.src.backend.privacy_mode import privacy_mode_enabled
from meshchatnext.src.backend.startup_recovery_auth import (
    load_startup_auth_state,
    startup_session_is_authorized,
)
from meshchatnext.src.path_utils import is_loopback_bind_host, request_client_ip

_FORWARDING_HEADERS = frozenset({"forwarded", "via", "x-real-ip"})


def _client_ip_is_loopback(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.strip().strip("[]").split("%", 1)[0])
    except ValueError:
        return False
    if address.is_loopback:
        return True
    return bool(
        address.version == 6 and address.ipv4_mapped and address.ipv4_mapped.is_loopback
    )


def _auth_setup_token_required(app, request) -> bool:
    """Require proof of console access unless this is a direct loopback UI."""
    client_ip = request_client_ip(
        request,
        get_trusted_proxy_cidrs(app.storage_dir),
    )
    has_forwarding_metadata = any(
        name.lower() in _FORWARDING_HEADERS or name.lower().startswith("x-forwarded-")
        for name in request.headers
    )
    return not (
        is_loopback_bind_host(app.listen_host)
        and _client_ip_is_loopback(client_ip)
        and not has_forwarding_metadata
    )


def register_auth_routes(routes, app):
    def setup_token_required(request) -> bool:
        password_missing = (
            app.config is None or app.config.auth_password_hash.get() is None
        )
        required = bool(
            app.auth_enabled
            and password_missing
            and not app._oidc_ready()
            and _auth_setup_token_required(app, request)
        )
        if required and app.config is not None:
            app._ensure_auth_setup_token()
        return required

    @routes.get(API_V1_PREFIX + "/server/security")
    async def server_security_get(request):
        settings = load_app_security_settings(app.storage_dir)
        return web.json_response(
            {
                "listen_host": app.listen_host,
                "listen_port": app.listen_port,
                "https_enabled": app.use_https,
                "is_loopback_bind": is_loopback_bind_host(app.listen_host),
                "web_ui_ip_allowlist": settings.get("web_ui_ip_allowlist", ""),
                "trusted_proxy_cidrs": settings.get("trusted_proxy_cidrs", ""),
                **app._landlock_status_dict(),
                "privacy_mode_enabled": privacy_mode_enabled(app.config),
                "auth_enabled": app.auth_enabled,
            },
        )

    @routes.patch(API_V1_PREFIX + "/server/security")
    async def server_security_patch(request):
        try:
            data = await read_json_limited(request)
        except PayloadTooLargeError:
            return http_payload_too_large()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return http_bad_request("Invalid JSON body")
        if not isinstance(data, dict):
            return http_bad_request("Invalid request body")
        try:
            updates = {}
            if "web_ui_ip_allowlist" in data:
                updates["web_ui_ip_allowlist"] = data.get("web_ui_ip_allowlist")
            if "trusted_proxy_cidrs" in data:
                updates["trusted_proxy_cidrs"] = data.get("trusted_proxy_cidrs")
            if updates:
                settings = save_app_security_settings(app.storage_dir, updates)
                await app._revoke_unauthorized_websocket_clients()
            else:
                settings = load_app_security_settings(app.storage_dir)
        except ValueError as exc:
            return http_bad_request(str(exc))
        return web.json_response(
            {
                "listen_host": app.listen_host,
                "listen_port": app.listen_port,
                "https_enabled": app.use_https,
                "is_loopback_bind": is_loopback_bind_host(app.listen_host),
                "web_ui_ip_allowlist": settings.get("web_ui_ip_allowlist", ""),
                "trusted_proxy_cidrs": settings.get("trusted_proxy_cidrs", ""),
                **app._landlock_status_dict(),
                "privacy_mode_enabled": privacy_mode_enabled(app.config),
                "auth_enabled": app.auth_enabled,
            },
        )

    @routes.get(API_V1_PREFIX + "/auth/csrf")
    async def auth_csrf(request):
        try:
            session = await get_session(request)
        except Exception as e:
            return http_error_from_exception(e, fallback_status=500)
        token = ensure_session_csrf_token(session)
        return web.json_response({"csrf_token": token})

    # auth status

    # auth status
    @routes.get(API_V1_PREFIX + "/auth/status")
    async def auth_status(request):
        if not app.current_context or not app.current_context.running:
            auth_state = load_startup_auth_state(app)
            authenticated = (
                await startup_session_is_authorized(request, auth_state)
                if auth_state.enabled
                else False
            )
            return web.json_response(
                {
                    "auth_enabled": auth_state.enabled,
                    "password_set": auth_state.password_set,
                    "authenticated": authenticated,
                    "network_ready": False,
                    "status": "starting",
                    "stage": app._startup_stage,
                    "demo_mode": app.demo_mode,
                    "auth_page_hint": app.auth_page_hint,
                    "setup_token_required": setup_token_required(request),
                    "oidc_enabled": auth_state.oidc_enabled,
                    "oidc_display_name": auth_state.oidc_display_name,
                },
            )
        try:
            session = await get_session(request)
            is_authenticated = session.get("authenticated", False)
            session_identity = session.get("identity_hash")

            # Verify that authentication is for the CURRENT active identity
            actually_authenticated = (
                is_authenticated
                and session_identity == app.identity.hash.hex()
                and app._auth_session_epoch_valid(session)
            )

            oidc_settings = app._oidc_settings()
            return web.json_response(
                {
                    "auth_enabled": app.auth_enabled,
                    "password_set": app.config.auth_password_hash.get() is not None,
                    "authenticated": actually_authenticated,
                    "network_ready": True,
                    "demo_mode": app.demo_mode,
                    "auth_page_hint": app.auth_page_hint,
                    "oidc_enabled": app._oidc_ready(),
                    "oidc_display_name": oidc_settings.display_name,
                    "setup_token_required": setup_token_required(request),
                },
            )
        except Exception:
            # Handle decryption failure gracefully by reporting as unauthenticated
            return web.json_response(
                {
                    "auth_enabled": app.auth_enabled,
                    "password_set": (
                        app.config.auth_password_hash.get() is not None
                        if app.config
                        else False
                    ),
                    "authenticated": False,
                    "network_ready": bool(
                        app.current_context and app.current_context.running,
                    ),
                    "demo_mode": app.demo_mode,
                    "auth_page_hint": app.auth_page_hint,
                    "oidc_enabled": app._oidc_ready(),
                    "oidc_display_name": app._oidc_settings().display_name,
                    "setup_token_required": setup_token_required(request),
                    "error": "Status unavailable",
                },
            )

    # auth setup

    # auth setup
    @routes.post(API_V1_PREFIX + "/auth/setup")
    async def auth_setup(request):
        blocked = app._enforce_login_access(request, SETUP_PATH)
        if blocked is not None:
            return blocked
        ip = request_client_ip(request, get_trusted_proxy_cidrs(app.storage_dir))
        ua = request.headers.get("User-Agent", "") or ""
        ua_h = user_agent_hash(ua)
        id_hash = app.identity.hash.hex()
        dao = app.database.access_attempts if app.database else None

        if app.config.auth_password_hash.get() is not None:
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    SETUP_PATH,
                    request.method,
                    "setup_already_done",
                    "",
                )
            return http_forbidden("Initial setup already completed")

        # On an OIDC-only deployment (no local password) a public setup
        # endpoint would let any caller bootstrap a credential and session,
        # bypassing the SSO boundary. Local password setup must instead run
        # after an OIDC login or through config/env.
        if app._oidc_ready():
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    SETUP_PATH,
                    request.method,
                    "setup_oidc_managed",
                    "",
                )
            return http_forbidden("Instance is managed by single sign-on")

        try:
            data = await read_json_limited(request)
        except PayloadTooLargeError:
            return http_payload_too_large()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    SETUP_PATH,
                    request.method,
                    "invalid_json",
                    "",
                )
            return http_bad_request("Invalid JSON body")
        if not isinstance(data, dict):
            return http_bad_request("Invalid request body")
        password = data.get("password")
        setup_token = data.get("setup_token")

        if not password or len(password) < 8:
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    SETUP_PATH,
                    request.method,
                    "weak_password",
                    "",
                )
            return http_bad_request("Password must be at least 8 characters long")

        async with app._auth_setup_lock:
            # Recheck mutable setup state while holding the same lock as the
            # token claim and password write.
            if app.config.auth_password_hash.get() is not None:
                return http_forbidden("Initial setup already completed")

            if setup_token_required(request) and not app._auth_setup_token_matches(
                setup_token,
            ):
                if dao:
                    dao.insert(
                        id_hash,
                        ip,
                        ua,
                        SETUP_PATH,
                        request.method,
                        "invalid_setup_token",
                        "",
                    )
                return http_forbidden("Invalid or missing setup token")

            password_hash = bcrypt.hashpw(
                password.encode("utf-8"),
                bcrypt.gensalt(),
            ).decode("utf-8")

            app.config.auth_password_hash.set(password_hash)
            # Revoke every pre-existing session before minting the new one,
            # then consume the bootstrap authority before releasing the lock.
            app._bump_auth_session_epoch()
            app._clear_auth_setup_token()

        session = await get_session(request)
        session.invalidate()
        session = await get_session(request)
        session["authenticated"] = True
        session["identity_hash"] = app.identity.hash.hex()
        session["session_epoch"] = app._current_auth_session_epoch()
        rotate_session_csrf_token(session)

        if dao:
            dao.insert(
                id_hash,
                ip,
                ua,
                SETUP_PATH,
                request.method,
                "success",
                "",
            )
            dao.upsert_trusted(id_hash, ip, ua_h)

        return web.json_response({"message": "Setup completed successfully"})

    # auth login

    # auth login
    @routes.post(API_V1_PREFIX + "/auth/login")
    async def auth_login(request):
        blocked = app._enforce_login_access(request, LOGIN_PATH)
        if blocked is not None:
            return blocked
        ip = request_client_ip(request, get_trusted_proxy_cidrs(app.storage_dir))
        ua = request.headers.get("User-Agent", "") or ""
        ua_h = user_agent_hash(ua)
        id_hash = app.identity.hash.hex()
        dao = app.database.access_attempts if app.database else None

        try:
            data = await read_json_limited(request)
        except PayloadTooLargeError:
            return http_payload_too_large()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    LOGIN_PATH,
                    request.method,
                    "invalid_json",
                    "",
                )
            return http_bad_request("Invalid JSON body")
        if not isinstance(data, dict):
            return http_bad_request("Invalid request body")
        password = data.get("password")

        password_hash = app.config.auth_password_hash.get()
        if password_hash is None:
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    LOGIN_PATH,
                    request.method,
                    "auth_not_setup",
                    "",
                )
            return http_forbidden("Auth not setup")

        if not password:
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    LOGIN_PATH,
                    request.method,
                    "password_required",
                    "",
                )
            return http_bad_request("Password required")

        if bcrypt.checkpw(
            password.encode("utf-8"),
            password_hash.encode("utf-8"),
        ):
            session = await get_session(request)
            session.invalidate()
            session = await get_session(request)
            session["authenticated"] = True
            session["identity_hash"] = app.identity.hash.hex()
            session["session_epoch"] = app._current_auth_session_epoch()
            rotate_session_csrf_token(session)
            if dao:
                dao.insert(
                    id_hash,
                    ip,
                    ua,
                    LOGIN_PATH,
                    request.method,
                    "success",
                    "",
                )
                dao.upsert_trusted(id_hash, ip, ua_h)
            return web.json_response({"message": "Login successful"})

        if dao:
            dao.insert(
                id_hash,
                ip,
                ua,
                LOGIN_PATH,
                request.method,
                "failed_password",
                "",
            )
        return http_unauthorized("Invalid password")

    # auth logout

    # auth logout
    @routes.post(API_V1_PREFIX + "/auth/logout")
    async def auth_logout(request):
        session = await get_session(request)
        identity = getattr(app, "identity", None)
        identity_hash = (
            identity.hash.hex()
            if identity is not None and getattr(identity, "hash", None) is not None
            else None
        )
        authenticated = bool(
            app.auth_enabled
            and session.get("authenticated", False)
            and identity_hash
            and session.get("identity_hash") == identity_hash
            and app._auth_session_epoch_valid(session)
        )

        if authenticated:
            # Cookie sessions have no server-side identifier, so logout uses the
            # documented all-session fallback: rotate the global epoch, then
            # revoke every control and audio socket minted under the old epoch.
            if not app._bump_auth_session_epoch():
                return http_unavailable("Unable to revoke authenticated sessions")
        session.invalidate()
        if authenticated:
            await app._revoke_authenticated_websocket_clients()
        return web.json_response({"message": "Logged out successfully"})

    # fetch com ports
