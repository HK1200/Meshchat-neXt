# SPDX-License-Identifier: 0BSD
"""HTTP routes: websocket_upgrade."""

from __future__ import annotations

import json
import logging
import time
from typing import cast

from aiohttp import (
    WSMessage,
    WSMsgType,
    web,
)
from aiohttp_session import get_session

from meshchatnext.src.backend.app_security_settings import (
    get_trusted_proxy_cidrs,
    get_websocket_allowed_hosts,
)
from meshchatnext.src.backend.http.errors import (
    http_forbidden,
    http_unauthorized,
    http_unavailable,
)
from meshchatnext.src.backend.websocket_config_guard import (
    websocket_origin_allowed,
    websocket_request_host_allowed,
)
from meshchatnext.src.backend.websocket_runtime import (
    WS_AUDIO_MAX_CLIENTS,
    WS_IDLE_TIMEOUT_SEC,
    WS_INBOUND_BYTE_BURST,
    WS_INBOUND_BYTE_RATE,
    WS_PARSE_ERROR_LOG_INTERVAL_SEC,
    WS_RATE_ABUSE_STRIKES,
    WS_RATE_RETRY_AFTER_SEC,
    TokenBucket,
    WebSocketConnectionSlots,
    client_is_idle,
    get_client_bucket,
    init_client_runtime,
    message_rate_cost,
    send_ws_error,
    touch_client_activity,
    utf8_size_within_budget,
    websocket_origin_policy_allows,
)
from meshchatnext.src.path_utils import is_loopback_bind_host, request_client_ip

logger = logging.getLogger(__name__)


def _reserve_websocket_slot(app) -> bool:
    """Reserve capacity before the upgrade yields to another request."""
    with app._websocket_clients_lock:
        max_clients = int(getattr(app, "max_websocket_clients", 64) or 64)
        pending = int(getattr(app, "_pending_websocket_clients", 0) or 0)
        if len(app.websocket_clients) + pending >= max_clients:
            return False
        app._pending_websocket_clients = pending + 1
        return True


def _register_reserved_websocket(app, websocket_response) -> None:
    """Atomically replace one pending reservation with a live client."""
    with app._websocket_clients_lock:
        pending = int(getattr(app, "_pending_websocket_clients", 0) or 0)
        if pending < 1:
            raise RuntimeError("WebSocket client slot was not reserved")
        app._pending_websocket_clients = pending - 1
        app.websocket_clients.append(websocket_response)


def _release_websocket_slot(app, websocket_response=None) -> None:
    """Release either a pending reservation or a registered client slot."""
    with app._websocket_clients_lock:
        if websocket_response is None:
            pending = int(getattr(app, "_pending_websocket_clients", 0) or 0)
            app._pending_websocket_clients = max(0, pending - 1)
            return
        try:
            app.websocket_clients.remove(websocket_response)
        except ValueError:
            pass


def _inbound_byte_bucket(app) -> TokenBucket:
    bucket = getattr(app, "_websocket_inbound_byte_bucket", None)
    if isinstance(bucket, TokenBucket):
        return bucket
    max_msg = int(
        getattr(app, "websocket_max_msg_size", None) or WS_INBOUND_BYTE_BURST,
    )
    bucket = TokenBucket(
        rate=WS_INBOUND_BYTE_RATE,
        burst=max(WS_INBOUND_BYTE_BURST, max_msg),
    )
    app._websocket_inbound_byte_bucket = bucket
    return bucket


async def _ws_rate_reject(app, websocket_response, request_id=None) -> bool:
    counters = getattr(app, "ws_counters", None)
    if counters is not None:
        counters.rate_limit_hits += 1
    strikes = int(
        getattr(websocket_response, "_meshchatnext_rate_strikes", 0) or 0,
    )
    strikes += 1
    websocket_response._meshchatnext_rate_strikes = strikes
    await send_ws_error(
        websocket_response,
        message="Rate limit exceeded",
        code="rate_limited",
        request_id=request_id,
        retry_after=WS_RATE_RETRY_AFTER_SEC,
    )
    if strikes >= WS_RATE_ABUSE_STRIKES:
        await websocket_response.close()
    return False


async def _reject_forbidden_ws_session(app, request):
    """Defense in depth: identity-bound session when password auth is on."""
    if not getattr(app, "auth_enabled", False):
        return None
    try:
        session = await get_session(request)
    except Exception:
        return http_unauthorized("Authentication required")
    identity_hash = None
    identity = getattr(app, "identity", None)
    if identity is not None and getattr(identity, "hash", None) is not None:
        identity_hash = identity.hash.hex()
    if not (
        session.get("authenticated", False)
        and identity_hash
        and session.get("identity_hash") == identity_hash
        and app._auth_session_epoch_valid(session)
    ):
        return http_unauthorized("Authentication required")
    return None


async def _ws_rate_gate(app, websocket_response, cost: float, request_id=None) -> bool:
    """Consume *cost* tokens. On exhaustion warn, strike, and close at the cap.

    Returns True when the frame may proceed, False when it was rejected.
    """
    bucket = get_client_bucket(websocket_response)
    if bucket.consume(cost):
        websocket_response._meshchatnext_rate_strikes = 0
        return True
    return await _ws_rate_reject(app, websocket_response, request_id)


async def _ws_inbound_gate(app, websocket_response, payload) -> bool:
    """Charge process-wide wire bytes and one message before parser dispatch."""
    bucket = _inbound_byte_bucket(app)
    budget = bucket.available()
    if isinstance(payload, str):
        frame_size = utf8_size_within_budget(payload, budget)
    elif isinstance(payload, (bytes, bytearray, memoryview)):
        frame_size = len(payload) if len(payload) <= budget else None
    else:
        frame_size = None
    if frame_size is None or not bucket.consume(frame_size):
        return await _ws_rate_reject(app, websocket_response)
    return await _ws_rate_gate(app, websocket_response, 1.0)


def _log_malformed_frame(websocket_response, frame_kind: str) -> None:
    """Retain malformed-frame visibility without allowing log amplification."""
    now = time.monotonic()
    last = getattr(websocket_response, "_meshchatnext_parse_error_logged", None)
    if last is not None and now - float(last) < WS_PARSE_ERROR_LOG_INTERVAL_SEC:
        return
    websocket_response._meshchatnext_parse_error_logged = now
    logger.warning("Rejected malformed WebSocket %s frame", frame_kind)


def _reject_forbidden_ws_origin(app, request):
    listen_host = getattr(app, "listen_host", None)
    auth_enabled = bool(getattr(app, "auth_enabled", False))
    trusted_proxy_cidrs = get_trusted_proxy_cidrs(app.storage_dir)
    if not websocket_request_host_allowed(
        request,
        listen_host=listen_host,
        allowed_public_hosts=get_websocket_allowed_hosts(),
        trusted_proxy_cidrs=trusted_proxy_cidrs,
    ):
        return http_forbidden("Forbidden host")
    if websocket_origin_policy_allows(
        request,
        listen_host=listen_host,
        auth_enabled=auth_enabled,
        trusted_proxy_cidrs=trusted_proxy_cidrs,
        origin_allowed_fn=websocket_origin_allowed,
        is_loopback_fn=is_loopback_bind_host,
    ):
        return None
    return http_forbidden("Forbidden origin")


def register_websocket_upgrade_routes(routes, app):
    connection_slots = WebSocketConnectionSlots()

    # handle websocket clients
    @routes.get("/ws")
    async def ws(request):
        forbidden = _reject_forbidden_ws_origin(app, request)
        if forbidden is not None:
            return forbidden
        forbidden_session = await _reject_forbidden_ws_session(app, request)
        if forbidden_session is not None:
            return forbidden_session
        if not _reserve_websocket_slot(app):
            return http_unavailable("Too many websocket clients")

        websocket_response = None
        slot_registered = False
        try:
            # Control and legacy large requests share the transport cap. The
            # process-wide byte bucket below bounds parser work across clients.
            max_msg = int(
                getattr(app, "websocket_max_msg_size", None) or WS_INBOUND_BYTE_BURST,
            )
            websocket_response = web.WebSocketResponse(
                max_msg_size=max_msg,
            )
            if not connection_slots.reserve(
                websocket_response,
                max_clients=int(getattr(app, "max_websocket_clients", 64) or 64),
            ):
                return http_unavailable("Too many websocket clients")
            await websocket_response.prepare(request)
            # aiohttp WebSocketResponse does not expose .request, so keep it for
            # session checks on authenticated mutators (nomadnet downloads, etc).
            websocket_response._meshchatnext_request = request
            websocket_response._meshchatnext_policy_authorizer = lambda: (
                app._websocket_session_authorized(websocket_response)
            )
            websocket_response._meshchatnext_session_authorized = (
                websocket_response._meshchatnext_policy_authorizer
            )
            init_client_runtime(websocket_response)

            async with app._identity_hotswap_lock:
                if not await app._bind_websocket_session(websocket_response):
                    return websocket_response
                _register_reserved_websocket(app, websocket_response)
                slot_registered = True
                session = app.active_sessions.add(
                    ip=request_client_ip(
                        request, get_trusted_proxy_cidrs(app.storage_dir)
                    ),
                    user_agent=request.headers.get("User-Agent"),
                )
                websocket_response._meshchatnext_session_id = session["id"]

            # send config to all clients. Must live inside the try/finally:
            # a send failure here would otherwise leave the client registered
            # forever and leak its session slot.
            await app.send_config_to_websocket_clients()
            await app.send_active_sessions_to_websocket_clients()

            while True:
                try:
                    message = cast(
                        "WSMessage",
                        await websocket_response.receive(
                            timeout=WS_IDLE_TIMEOUT_SEC,
                        ),
                    )
                except TimeoutError:
                    # No inbound frame within the idle window. Close only when
                    # activity is actually stale so receive-only listeners on a
                    # busy broadcast stream keep their socket.
                    if not client_is_idle(websocket_response):
                        continue
                    counters = getattr(app, "ws_counters", None)
                    if counters is not None:
                        counters.idle_closes += 1
                    break
                if message.type in (
                    WSMsgType.CLOSE,
                    WSMsgType.CLOSING,
                    WSMsgType.CLOSED,
                    WSMsgType.ERROR,
                ):
                    if message.type == WSMsgType.ERROR:
                        print(
                            f"ws connection error {websocket_response.exception()}",
                        )
                    break
                if not await app._websocket_session_authorized(websocket_response):
                    await websocket_response.close(
                        code=1008, message=b"Access policy changed"
                    )
                    break
                if message.type == WSMsgType.TEXT:
                    touch_client_activity(websocket_response)
                    counters = getattr(app, "ws_counters", None)
                    if counters is not None:
                        counters.msgs_in += 1
                    if not await _ws_inbound_gate(
                        app,
                        websocket_response,
                        message.data,
                    ):
                        if websocket_response.closed:
                            break
                        continue
                    try:
                        data = json.loads(message.data)
                    except Exception:
                        _log_malformed_frame(websocket_response, "text")
                        await send_ws_error(
                            websocket_response,
                            message="Invalid JSON",
                            code="invalid_json",
                        )
                        continue
                    msg_type = data.get("type") if isinstance(data, dict) else None
                    cost = message_rate_cost(
                        msg_type.strip() if isinstance(msg_type, str) else None
                    )
                    additional_cost = max(0.0, cost - 1.0)
                    if additional_cost:
                        if not await _ws_rate_gate(
                            app,
                            websocket_response,
                            additional_cost,
                            request_id=data.get("request_id")
                            if isinstance(data, dict)
                            else None,
                        ):
                            if websocket_response.closed:
                                break
                            continue
                    try:
                        await app.on_websocket_data_received(websocket_response, data)
                    except Exception as e:
                        print("failed to process client message")
                        print(e)
                        await send_ws_error(
                            websocket_response,
                            message="Handler failed",
                            code="handler_failed",
                            request_id=data.get("request_id")
                            if isinstance(data, dict)
                            else None,
                        )
                elif message.type == WSMsgType.BINARY:
                    touch_client_activity(websocket_response)
                    # Binary frames share the same pre-decode process budget.
                    if not await _ws_inbound_gate(
                        app,
                        websocket_response,
                        message.data,
                    ):
                        if websocket_response.closed:
                            break
                        continue
                    try:
                        await app.on_websocket_binary_received(
                            websocket_response,
                            message.data,
                        )
                    except Exception as e:
                        print("failed to process binary client message")
                        print(e)

                if client_is_idle(websocket_response):
                    counters = getattr(app, "ws_counters", None)
                    if counters is not None:
                        counters.idle_closes += 1
                    break
            return websocket_response
        finally:
            # Upgrade failures release pending reservations; connected clients
            # release the registered slot and all associated runtime state.
            if websocket_response is not None:
                try:
                    await websocket_response.close()
                except Exception:
                    pass
            connection_slots.release(websocket_response)
            if slot_registered:
                _release_websocket_slot(app, websocket_response)
                app._detach_active_session(websocket_response)
                app._cancel_rns_link_tasks_for_client(websocket_response)
                app._clear_active_downloads_for_client(websocket_response)
                app._clear_page_file_grants_for_client(websocket_response)
                await app.send_active_sessions_to_websocket_clients()
            else:
                _release_websocket_slot(app)

    @routes.get("/ws/telephone/audio")
    async def telephone_audio_ws(request):
        forbidden = _reject_forbidden_ws_origin(app, request)
        if forbidden is not None:
            return forbidden
        forbidden_session = await _reject_forbidden_ws_session(app, request)
        if forbidden_session is not None:
            return forbidden_session
        websocket_response = web.WebSocketResponse(
            # Cap well above a normal PCM frame (tens of KB) but far below prior 5 MiB.
            max_msg_size=256 * 1024,
        )
        max_clients = int(getattr(app, "max_websocket_clients", 64) or 64)
        if not connection_slots.reserve(
            websocket_response,
            max_clients=max_clients,
            audio=True,
            max_audio_clients=WS_AUDIO_MAX_CLIENTS,
        ):
            return http_unavailable("Too many websocket clients")
        registered = False

        attached = False
        try:
            await websocket_response.prepare(request)
            websocket_response._meshchatnext_request = request
            websocket_response._meshchatnext_policy_authorizer = lambda: (
                app._websocket_session_authorized(websocket_response)
            )
            websocket_response._meshchatnext_session_authorized = (
                websocket_response._meshchatnext_policy_authorizer
            )
            init_client_runtime(websocket_response)

            if getattr(app, "demo_mode", False):
                await websocket_response.send_str(
                    json.dumps(
                        {
                            "type": "error",
                            "message": "Demo mode is read-only",
                            "code": "demo_readonly",
                        },
                    ),
                )
                return websocket_response

            # Chaquopy Android and headless/web deployments have no usable LXST
            # host audio device, so always allow the websocket bridge.
            web_audio_allowed = (
                app.web_audio_bridge.config_enabled() or app.web_audio_required()
            )
            if not web_audio_allowed:
                await websocket_response.send_str(
                    json.dumps(
                        {"type": "error", "message": "Web audio is disabled in config"},
                    ),
                )
                return websocket_response

            # Include idle/unattached audio sockets in identity revocation and
            # make initial bridge attachment atomic with the accepted identity.
            async with app._identity_hotswap_lock:
                if not await app._bind_websocket_session(websocket_response):
                    await websocket_response.close()
                    return websocket_response
                app.web_audio_clients.append(websocket_response)
                registered = True
                if not await app._websocket_session_authorized(websocket_response):
                    return websocket_response
                await app.web_audio_bridge.send_status(websocket_response)
                # Policy or the session epoch can change during the status write.
                if not await app._websocket_session_authorized(websocket_response):
                    return websocket_response
                attached = app.web_audio_bridge.attach_client(websocket_response)
                if not attached:
                    await websocket_response.send_str(
                        json.dumps(
                            {
                                "type": "error",
                                "message": "No active call to attach",
                            },
                        ),
                    )
                    return websocket_response

            while True:
                try:
                    message = cast(
                        "WSMessage",
                        await websocket_response.receive(
                            timeout=WS_IDLE_TIMEOUT_SEC,
                        ),
                    )
                except TimeoutError:
                    if not client_is_idle(websocket_response):
                        continue
                    break
                if message.type in (
                    WSMsgType.CLOSE,
                    WSMsgType.CLOSING,
                    WSMsgType.CLOSED,
                    WSMsgType.ERROR,
                ):
                    if message.type == WSMsgType.ERROR:
                        print(
                            f"telephone audio ws error "
                            f"{websocket_response.exception()}",
                        )
                    break
                if not await app._websocket_session_authorized(
                    websocket_response,
                ):
                    break
                touch_client_activity(websocket_response)
                if message.type == WSMsgType.BINARY:
                    # Only accept PCM after a successful attach for this socket.
                    # Audio frames are real-time paced so they bypass the
                    # message bucket but stay bounded by max_msg_size.
                    if websocket_response in app.web_audio_bridge.clients:
                        app.web_audio_bridge.push_client_frame(message.data)
                elif message.type == WSMsgType.TEXT:
                    text_bytes = len(message.data.encode("utf-8"))
                    if not await _ws_rate_gate(
                        app,
                        websocket_response,
                        message_rate_cost(None, byte_length=text_bytes),
                    ):
                        if websocket_response.closed:
                            break
                        continue
                    try:
                        data = json.loads(message.data)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    if not isinstance(data, dict):
                        continue
                    if data.get("type") == "attach":
                        attached = (
                            app.web_audio_bridge.attach_client(websocket_response)
                            or attached
                        )
                    elif data.get("type") == "ping":
                        await websocket_response.send_str(
                            json.dumps({"type": "pong"}),
                        )
        finally:
            if registered:
                try:
                    app.web_audio_clients.remove(websocket_response)
                except ValueError:
                    pass
            try:
                if attached:
                    app.web_audio_bridge.detach_client(websocket_response)
            finally:
                try:
                    await websocket_response.close()
                except Exception:
                    pass
                connection_slots.release(websocket_response)
        return websocket_response
