# SPDX-License-Identifier: 0BSD

"""Regression references for WebSocket parser and connection resource caps."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from meshchatnext.src.backend.http.routes.websocket_upgrade import (
    _register_reserved_websocket,
    _release_websocket_slot,
    _reserve_websocket_slot,
    _ws_inbound_gate,
)
from meshchatnext.src.backend.websocket_runtime import (
    TokenBucket,
    init_client_runtime,
)


@pytest.mark.asyncio
async def test_pending_upgrades_share_atomic_client_cap():
    app = SimpleNamespace(
        _pending_websocket_clients=0,
        _websocket_clients_lock=threading.Lock(),
        max_websocket_clients=2,
        websocket_clients=[],
    )

    async def reserve_after_yield():
        await asyncio.sleep(0)
        return _reserve_websocket_slot(app)

    reservations = await asyncio.gather(
        reserve_after_yield(),
        reserve_after_yield(),
        reserve_after_yield(),
    )

    assert reservations.count(True) == 2
    assert reservations.count(False) == 1
    assert app._pending_websocket_clients == 2

    client = object()
    _register_reserved_websocket(app, client)
    assert app.websocket_clients == [client]
    assert app._pending_websocket_clients == 1
    assert _reserve_websocket_slot(app) is False

    _release_websocket_slot(app)
    _release_websocket_slot(app, client)
    assert app._pending_websocket_clients == 0
    assert app.websocket_clients == []


def _client():
    client = SimpleNamespace(
        close=AsyncMock(),
        closed=False,
        send_str=AsyncMock(),
    )
    init_client_runtime(client)
    return client


@pytest.mark.asyncio
async def test_inbound_byte_budget_is_shared_before_dispatch():
    app = SimpleNamespace(
        _websocket_inbound_byte_bucket=TokenBucket(rate=0, burst=8),
        ws_counters=None,
    )
    first = _client()
    second = _client()

    assert await _ws_inbound_gate(app, first, "12345") is True
    assert await _ws_inbound_gate(app, second, b"1234") is False
    second.send_str.assert_awaited_once()


@pytest.mark.asyncio
async def test_inbound_byte_budget_preserves_ordinary_messages():
    app = SimpleNamespace(
        _websocket_inbound_byte_bucket=TokenBucket(rate=0, burst=64),
        ws_counters=None,
    )
    client = _client()

    assert await _ws_inbound_gate(app, client, '{"type":"ping"}') is True
    assert client.send_str.await_count == 0
