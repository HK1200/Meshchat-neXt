# SPDX-License-Identifier: 0BSD
"""Room sends rejected before transmission can wait for an existing session."""

import asyncio
import json

import pytest

from tests.backend.test_rrc_api import _find_handler, _make_request
from tests.backend.test_rrc_server import _loopback_client_hub


def installed_room(mock_app, tmp_path, monkeypatch):
    server, hub = _loopback_client_hub(tmp_path)
    hub.auto_reconnect = True
    hub._had_session = True
    manager = mock_app.rrc_manager
    monkeypatch.setattr(
        manager,
        "find_hub_by_hex",
        lambda address: hub if address == hub.hub_hash.hex() else None,
    )
    handler = _find_handler(
        mock_app, "/api/v1/rrc/hubs/{hub_hash}/rooms/{room}/messages", "POST"
    )
    request = _make_request(
        json_body={"text": "private reconnect send"},
        match_info={"hub_hash": hub.hub_hash.hex(), "room": "general"},
    )
    return server, hub, manager, handler, request


@pytest.mark.asyncio
async def test_existing_room_send_waits_for_reconnect_and_sends_once(
    mock_app, tmp_path, monkeypatch
):
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    link, hub.link = hub.link, None
    resumed = asyncio.Event()

    async def recover():
        await asyncio.sleep(0.01)
        hub.link = link
        resumed.set()

    recovery = asyncio.create_task(recover())
    try:
        response = await handler(request)
        assert response.status == 200, json.loads(response.body)
        assert resumed.is_set(), "The response must follow actual connection recovery"
        messages = [
            m for m in hub.messages["general"] if m.text == "private reconnect send"
        ]
        assert len(messages) == 1
        assert messages[0].delivery == "sent"
        assert not hub._pending_delivery
    finally:
        recovery.cancel()
        await asyncio.gather(recovery, return_exceptions=True)


@pytest.mark.asyncio
async def test_manual_disconnect_does_not_defer_or_send(
    mock_app, tmp_path, monkeypatch
):
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub.link = None
    hub._manual_disconnect = True
    response = await asyncio.wait_for(handler(request), 0.1)
    assert response.status == 400
    assert not hub._pending_delivery
    assert not [
        m for m in hub.messages.get("general", []) if m.text == "private reconnect send"
    ]


@pytest.mark.asyncio
async def test_removing_room_while_waiting_cancels_send(
    mock_app, tmp_path, monkeypatch
):
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub.link = None

    async def revoke():
        await asyncio.sleep(0.01)
        hub.rooms.discard("general")

    revocation = asyncio.create_task(revoke())
    try:
        response = await handler(request)
        assert response.status == 400
        assert "general" not in hub.rooms, (
            "The handler must have waited for the removal"
        )
        assert not hub._pending_delivery
    finally:
        revocation.cancel()
        await asyncio.gather(revocation, return_exceptions=True)


@pytest.mark.asyncio
async def test_stopping_service_while_waiting_cancels_send(
    mock_app, tmp_path, monkeypatch
):
    _server, hub, original_manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub.link = None

    async def revoke():
        await asyncio.sleep(0.01)
        mock_app.rrc_manager = None

    revocation = asyncio.create_task(revoke())
    try:
        response = await handler(request)
        assert response.status in (400, 503)
        assert mock_app.rrc_manager is None, (
            "The handler must have observed service shutdown"
        )
        assert not hub._pending_delivery
    finally:
        mock_app.rrc_manager = original_manager
        revocation.cancel()
        await asyncio.gather(revocation, return_exceptions=True)


@pytest.mark.asyncio
async def test_command_rejected_before_send_is_not_replayed(
    mock_app, tmp_path, monkeypatch
):
    _server, hub, _manager, handler, _request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub.link = None
    request = _make_request(
        json_body={"text": "/mode general +r"},
        match_info={"hub_hash": hub.hub_hash.hex(), "room": "general"},
    )
    response = await asyncio.wait_for(handler(request), 0.1)
    assert response.status == 400
    assert not hub._pending_delivery


@pytest.mark.asyncio
async def test_canceling_waiting_request_does_not_send_later(
    mock_app, tmp_path, monkeypatch
):
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    link, hub.link = hub.link, None
    task = asyncio.create_task(handler(request))
    await asyncio.sleep(0.01)
    assert not task.done(), (
        "A reconnecting send must remain pending without blocking the loop"
    )
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    hub.link = link
    await asyncio.sleep(0)
    assert not [
        m for m in hub.messages.get("general", []) if m.text == "private reconnect send"
    ]
    assert not hub._pending_delivery


@pytest.mark.asyncio
async def test_retry_waits_for_rejoin_acknowledgement(mock_app, tmp_path, monkeypatch):
    from meshchatnext.src.backend.http.routes import rrc as routes

    monkeypatch.setattr(routes, "RRC_RECONNECT_SEND_POLL_SECONDS", 0.001)
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    link, hub.link = hub.link, None
    acknowledged = asyncio.Event()

    async def recover():
        await asyncio.sleep(0.005)
        hub._pending_joins.add("general")
        hub.link = link
        await asyncio.sleep(0.02)
        hub._pending_joins.discard("general")
        acknowledged.set()

    recovery = asyncio.create_task(recover())
    try:
        response = await handler(request)
        assert response.status == 200
        assert acknowledged.is_set(), (
            "Link recovery alone does not confirm room rejoining"
        )
        assert (
            len(
                [
                    m
                    for m in hub.messages["general"]
                    if m.text == "private reconnect send"
                ]
            )
            == 1
        )
    finally:
        recovery.cancel()
        await asyncio.gather(recovery, return_exceptions=True)


@pytest.mark.asyncio
async def test_uncertain_runtime_error_is_not_retried(mock_app, tmp_path, monkeypatch):
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    original = hub.send_message
    calls = []

    def accepted_then_uncertain(room, text):
        calls.append(text)
        original(room, text)
        raise RuntimeError(
            "not connected"
        )  # Same wording, without the pre-send guarantee.

    monkeypatch.setattr(hub, "send_message", accepted_then_uncertain)
    response = await asyncio.wait_for(handler(request), 0.1)
    assert response.status == 400
    assert calls == ["private reconnect send"]
    assert (
        len([m for m in hub.messages["general"] if m.text == "private reconnect send"])
        == 1
    )


@pytest.mark.asyncio
async def test_room_send_wait_has_a_deadline(mock_app, tmp_path, monkeypatch):
    from meshchatnext.src.backend.http.routes import rrc as routes

    monkeypatch.setattr(routes, "RRC_RECONNECT_SEND_WAIT_SECONDS", 0.02)
    monkeypatch.setattr(routes, "RRC_RECONNECT_SEND_POLL_SECONDS", 0.001)
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub.link = None
    response = await asyncio.wait_for(handler(request), 0.1)
    assert response.status == 400
    assert "not recovered" in json.loads(response.body)["message"]
    assert not hub._pending_delivery


@pytest.mark.asyncio
async def test_disabled_reconnect_does_not_defer_send(mock_app, tmp_path, monkeypatch):
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub.link = None
    hub.auto_reconnect = False
    response = await asyncio.wait_for(handler(request), 0.1)
    assert response.status == 400
    assert not hub._pending_delivery


@pytest.mark.asyncio
async def test_hub_rate_limit_is_not_retried(mock_app, tmp_path, monkeypatch):
    import time

    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    hub._send_budget_tokens = 0.0
    hub._send_budget_last = time.monotonic()
    response = await asyncio.wait_for(handler(request), 0.1)
    assert response.status == 429
    assert not hub._pending_delivery
    assert not [
        m for m in hub.messages.get("general", []) if m.text == "private reconnect send"
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unready", ["pending_join", "missing_membership", "not_welcomed"]
)
@pytest.mark.parametrize("action", [False, True])
async def test_active_link_send_waits_for_pending_room_join(
    mock_app, tmp_path, monkeypatch, unready, action
):
    from meshchatnext.src.backend.http.routes import rrc as routes

    monkeypatch.setattr(routes, "RRC_RECONNECT_SEND_POLL_SECONDS", 0.001)
    _server, hub, _manager, handler, request = installed_room(
        mock_app, tmp_path, monkeypatch
    )
    if action:
        request = _make_request(
            json_body={"text": "private reconnect send", "action": True},
            match_info={"hub_hash": hub.hub_hash.hex(), "room": "general"},
        )
    if unready == "pending_join":
        hub._pending_joins.add("general")
    elif unready == "missing_membership":
        hub.members.clear()
    else:
        hub.welcomed = False
    task = asyncio.create_task(handler(request))
    try:
        await asyncio.sleep(0.02)
        assert not task.done(), "An active link does not confirm the room rejoin"
        assert not [
            m for m in hub.messages["general"] if m.text == "private reconnect send"
        ]
        assert not hub._pending_delivery
        hub._pending_joins.discard("general")
        hub.welcomed = True
        hub.members.setdefault("general", set()).add(hub._own_hash())
        response = await asyncio.wait_for(task, 0.2)
        assert response.status == 200
        own = [m for m in hub.messages["general"] if m.text == "private reconnect send"]
        assert len(own) == 1 and own[0].delivery == "sent"
        assert own[0].kind == ("action" if action else "msg")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
