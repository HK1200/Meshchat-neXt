# SPDX-License-Identifier: 0BSD

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from meshchatnext.meshchat import ReticulumMeshChat
from meshchatnext.src.backend.app_security_settings import save_app_security_settings
from meshchatnext.src.backend.websocket_config_guard import (
    WEBSOCKET_MUTATOR_TYPES,
    WEBSOCKET_PUBLIC_TYPES,
    WEBSOCKET_READ_TYPES,
    websocket_type_requires_auth,
)


def _run_async_immediate(coro):
    return asyncio.create_task(coro)


def test_websocket_type_requires_auth_classifies_mutators():
    for msg_type in WEBSOCKET_MUTATOR_TYPES:
        assert websocket_type_requires_auth(msg_type) is True


def test_websocket_type_requires_auth_allows_only_public_types():
    for msg_type in WEBSOCKET_PUBLIC_TYPES:
        assert websocket_type_requires_auth(msg_type) is False
    for msg_type in WEBSOCKET_READ_TYPES:
        assert websocket_type_requires_auth(msg_type) is True


@pytest.mark.asyncio
async def test_websocket_mutator_rejected_without_session_when_auth_enabled(mock_app):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set("hash")
    client = MagicMock()
    client.request = MagicMock()
    client.send_str = AsyncMock()

    with (
        patch.object(mock_app, "_websocket_session_authorized", return_value=False),
        patch(
            "meshchatnext.meshchat.AsyncUtils.run_async",
            side_effect=_run_async_immediate,
        ),
    ):
        await mock_app.on_websocket_data_received(
            client,
            {"type": "keyboard_shortcuts.set", "shortcuts": []},
        )
        await asyncio.sleep(0)

    client.send_str.assert_awaited_once()
    payload = client.send_str.await_args.args[0]
    assert '"Authentication required"' in payload


@pytest.mark.asyncio
async def test_websocket_session_authorized_uses_attached_request(mock_app):
    """Aiohttp WebSocketResponse has no .request. Mutators must use the attached one."""
    mock_app.config.auth_enabled.set(True)
    identity_hash = "ab" * 16
    mock_app.identity = MagicMock()
    mock_app.identity.hash.hex.return_value = identity_hash

    client = MagicMock(spec=["send_str", "_meshchatnext_request"])
    client._meshchatnext_request = MagicMock()
    session = {
        "authenticated": True,
        "identity_hash": identity_hash,
        "session_epoch": mock_app._current_auth_session_epoch(),
    }

    with patch("meshchatnext.meshchat.get_session", AsyncMock(return_value=session)):
        assert await mock_app._websocket_session_authorized(client) is True


@pytest.mark.asyncio
async def test_websocket_binding_rejects_replacement_identity(mock_app):
    """A socket accepted for one identity must not inherit another identity's auth."""
    mock_app.config.auth_enabled.set(True)
    identity_a = "ab" * 16
    identity_b = "cd" * 16
    mock_app.identity = MagicMock()
    mock_app.identity.hash.hex.return_value = identity_a

    class Client:
        pass

    client = Client()
    client._meshchatnext_request = MagicMock()
    session = {
        "authenticated": True,
        "identity_hash": identity_a,
        "session_epoch": mock_app._current_auth_session_epoch(),
    }

    with patch("meshchatnext.meshchat.get_session", AsyncMock(return_value=session)):
        assert await mock_app._bind_websocket_session(client) is True
        assert await mock_app._websocket_session_authorized(client) is True

    mock_app.identity.hash.hex.return_value = identity_b
    assert await mock_app._websocket_session_authorized(client) is False


@pytest.mark.asyncio
async def test_websocket_session_authorized_false_without_attached_request(mock_app):
    mock_app.config.auth_enabled.set(True)
    client = MagicMock(spec=["send_str"])
    assert await mock_app._websocket_session_authorized(client) is False


def _client_from_ip(ip):
    client = MagicMock()
    request = MagicMock()
    request.remote = ip
    request.headers = {}
    client._meshchatnext_request = request
    client.send_str = AsyncMock()
    client.close = AsyncMock()
    return client


@pytest.mark.asyncio
async def test_websocket_session_authorized_rechecks_current_allowlist(mock_app):
    mock_app.config.auth_enabled.set(False)
    client = _client_from_ip("203.0.113.9")

    assert await mock_app._websocket_session_authorized(client) is True

    save_app_security_settings(
        mock_app.storage_dir,
        {"web_ui_ip_allowlist": "192.168.50.0/24"},
    )

    assert await mock_app._websocket_session_authorized(client) is False


@pytest.mark.asyncio
async def test_live_policy_change_revokes_control_and_audio_clients(mock_app):
    mock_app.config.auth_enabled.set(False)
    allowed = _client_from_ip("192.168.50.4")
    blocked = _client_from_ip("203.0.113.9")
    audio = _client_from_ip("203.0.113.10")
    mock_app.websocket_clients = [allowed, blocked]
    bridge = MagicMock()
    bridge.clients = {audio}
    mock_app.web_audio_bridge = bridge
    save_app_security_settings(
        mock_app.storage_dir,
        {"web_ui_ip_allowlist": "192.168.50.0/24"},
    )

    revoked = await mock_app._revoke_unauthorized_websocket_clients()

    assert revoked == 2
    allowed.close.assert_not_awaited()
    blocked.close.assert_awaited_once()
    audio.close.assert_awaited_once()
    bridge.detach_client.assert_called_once_with(audio)


@pytest.mark.asyncio
async def test_private_broadcast_excludes_client_blocked_by_current_policy(mock_app):
    mock_app.config.auth_enabled.set(False)
    allowed = _client_from_ip("192.168.50.4")
    blocked = _client_from_ip("203.0.113.9")
    mock_app.websocket_clients = [allowed, blocked]
    mock_app._ws_coalesce = None
    save_app_security_settings(
        mock_app.storage_dir,
        {"web_ui_ip_allowlist": "192.168.50.0/24"},
    )
    broadcast = ReticulumMeshChat.websocket_broadcast.__get__(
        mock_app,
        ReticulumMeshChat,
    )

    await broadcast({"type": "lxmf.delivery", "id": "private-event"})

    allowed.send_str.assert_awaited_once()
    blocked.send_str.assert_not_awaited()
    blocked.close.assert_awaited_once()
    assert blocked not in mock_app.websocket_clients


@pytest.mark.asyncio
async def test_enabling_auth_revokes_stale_sockets_before_config_broadcast(mock_app):
    mock_app.config.auth_enabled.set(False)
    mock_app._revoke_unauthorized_websocket_clients = AsyncMock(return_value=1)

    await mock_app.update_config({"auth_enabled": True})

    mock_app._revoke_unauthorized_websocket_clients.assert_awaited_once()


@pytest.mark.asyncio
async def test_nomadnet_page_download_not_rejected_when_ws_request_attached(mock_app):
    mock_app.config.auth_enabled.set(True)
    identity_hash = "cd" * 16
    mock_app.identity = MagicMock()
    mock_app.identity.hash.hex.return_value = identity_hash

    client = MagicMock(spec=["send_str", "_meshchatnext_request"])
    client._meshchatnext_request = MagicMock()
    client.send_str = AsyncMock()
    session = {
        "authenticated": True,
        "identity_hash": identity_hash,
        "session_epoch": mock_app._current_auth_session_epoch(),
    }

    with (
        patch("meshchatnext.meshchat.get_session", AsyncMock(return_value=session)),
        patch(
            "meshchatnext.meshchat.AsyncUtils.run_async",
            side_effect=_run_async_immediate,
        ),
    ):
        await mock_app.on_websocket_data_received(
            client,
            {
                "type": "nomadnet.page.download",
                # Intentionally incomplete payload: auth must pass before handler
                # returns early for missing nomadnet_page_download.
            },
        )
        await asyncio.sleep(0)

    for call in client.send_str.await_args_list:
        assert "Authentication required" not in call.args[0]
        assert "Rejected unauthorized" not in call.args[0]


@pytest.mark.asyncio
async def test_websocket_read_rejected_without_session_when_auth_enabled(mock_app):
    mock_app.config.auth_enabled.set(True)
    client = MagicMock()
    client.request = MagicMock()
    client.send_str = AsyncMock()

    with (
        patch.object(mock_app, "_websocket_session_authorized", return_value=False),
        patch(
            "meshchatnext.meshchat.AsyncUtils.run_async",
            side_effect=_run_async_immediate,
        ),
    ):
        await mock_app.on_websocket_data_received(
            client,
            {
                "type": "nomadnet.page.archives.get",
                "destination_hash": "aa" * 16,
                "page_path": "index.mu",
            },
        )
        await asyncio.sleep(0)

    client.send_str.assert_awaited()
    payload = client.send_str.await_args.args[0]
    assert '"Authentication required"' in payload


@pytest.mark.asyncio
async def test_websocket_config_set_ignores_auth_enabled(mock_app):
    mock_app.config.auth_enabled.set(True)
    mock_app.config.auth_password_hash.set("existing-hash")
    mock_app.config.privacy_mode_enabled.set(True)

    client = object()
    with patch.object(mock_app, "_websocket_session_authorized", return_value=True):
        await mock_app.on_websocket_data_received(
            client,
            {
                "type": "config.set",
                "config": {
                    "display_name": "Updated Peer",
                    "auth_enabled": False,
                    "auth_password_hash": None,
                    "privacy_mode_enabled": False,
                },
            },
        )

    assert mock_app.config.auth_enabled.get() is True
    assert mock_app.config.auth_password_hash.get() == "existing-hash"
    assert mock_app.config.privacy_mode_enabled.get() is True
    assert mock_app.config.display_name.get() == "Updated Peer"
