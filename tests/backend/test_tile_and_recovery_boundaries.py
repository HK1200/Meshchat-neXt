# SPDX-License-Identifier: 0BSD

"""Exercise tile export and startup recovery without external network access."""

import asyncio
import socket
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from meshchatnext.src.backend import map_tile_security as tiles
from meshchatnext.src.backend import startup_recovery_auth as recovery

_TEMPLATE = "https://tiles.example/{z}/{x}/{y}.png"


@pytest.mark.parametrize(
    "value",
    [
        None,
        "https://tiles.example/" + "a" * 4096,
        "https://tiles.example:bad/{z}/{x}/{y}",
        "https://tiles.example:0/{z}/{x}/{y}",
        "https://tiles.example/{z}/{x}/{y}#fragment",
        "https://%74iles.example/{z}/{x}/{y}",
        "https://./{z}/{x}/{y}",
        "https://a..example/{z}/{x}/{y}",
        _TEMPLATE + "{",
        _TEMPLATE + "{unknown}",
    ],
)
def test_invalid_tile_inputs_are_rejected(value):
    with pytest.raises(tiles.MapTileSecurityError):
        tiles.validate_tile_server_template(value)


def test_render_rechecks_template_origin_and_fields():
    template = tiles.validate_tile_server_template(_TEMPLATE)
    with pytest.raises(tiles.MapTileSecurityError, match="origin"):
        replace(template, port=8443).render(1, 0, 1)
    with pytest.raises(tiles.MapTileSecurityError, match="unresolved"):
        replace(template, value=_TEMPLATE + "{other}").render(1, 0, 1)


@pytest.mark.asyncio
async def test_ipv6_literal_pins_family_and_port_without_dns():
    url = "https://[2606:4700:4700::1111]:8443/{z}/{x}/{y}"
    with patch.object(asyncio.get_running_loop(), "getaddrinfo") as lookup:
        server = await tiles.resolve_public_tile_server(url)
        assert server.render(2, 1, 0) == "https://[2606:4700:4700::1111]:8443/2/1/0"
        resolve = server.resolver.resolve
        host = server.template.host
        records = await resolve(host, 8443, socket.AF_INET6)
        assert [record["host"] for record in records] == [host]
        with pytest.raises(OSError, match="family"):
            await resolve(host, 8443, socket.AF_INET)
        with pytest.raises(OSError, match="origin"):
            await resolve(host, 443, socket.AF_INET6)
        with pytest.raises(OSError, match="invalid"):
            await resolve("a..example", 8443)
        await server.resolver.close()
        with pytest.raises(OSError, match="family"):
            await resolve(host, 8443, socket.AF_INET6)
        lookup.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (TimeoutError(), "timed out"),
        (OSError(), "could not be resolved"),
        ([(socket.AF_UNSPEC, 0, 0, "", ())], "no usable"),
        ([(socket.AF_INET, 0, 0, "", ("invalid", 443))], "invalid network"),
    ],
)
async def test_tile_lookup_fails_closed(result, reason):
    lookup = AsyncMock()
    if isinstance(result, Exception):
        lookup.side_effect = result
    else:
        lookup.return_value = result
    with (
        patch.object(asyncio.get_running_loop(), "getaddrinfo", lookup),
        pytest.raises(tiles.MapTileSecurityError, match=reason),
    ):
        await tiles.resolve_public_tile_server(_TEMPLATE)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "reason"),
    [
        ({"Content-Encoding": "gzip"}, "Compressed"),
        ({"Content-Type": "text/html"}, "supported raster"),
        ({"Content-Length": "oops"}, "length is invalid"),
        ({"Content-Length": "-1"}, "size limit"),
    ],
)
async def test_invalid_headers_rejected_before_body_read(headers, reason):
    response = SimpleNamespace(headers={"Content-Type": "image/jpeg", **headers})
    with pytest.raises(tiles.MapTileSecurityError, match=reason):
        await tiles.read_limited_tile_response(response)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mime", "body"),
    [
        ("image/jpeg", b"\xff\xd8\xffdata\xff\xd9"),
        ("image/webp", b"RIFF\x08\x00\x00\x00WEBPdata"),
    ],
)
async def test_split_signatures_and_truncated_tile_bodies(mime, body):
    async def chunks(_size):
        yield body[:2]
        yield body[2:]

    response = SimpleNamespace(
        headers={"Content-Type": mime},
        content=SimpleNamespace(iter_chunked=chunks),
    )
    assert await tiles.read_limited_tile_response(response) == body
    body = body[:-1]
    with pytest.raises(tiles.MapTileSecurityError, match="signature"):
        await tiles.read_limited_tile_response(response)


@pytest.mark.parametrize("broken_schema", [True, False])
def test_recovery_rejects_unreadable_config_and_invalid_epoch(tmp_path, broken_schema):
    identity = SimpleNamespace(hash=b"operator")
    folder = tmp_path / "identities" / identity.hash.hex()
    folder.mkdir(parents=True)
    connection = sqlite3.connect(folder / "database.db")
    try:
        if not broken_schema:
            connection.execute("CREATE TABLE config (key TEXT, value TEXT)")
            connection.execute(
                "INSERT INTO config VALUES ('auth_session_epoch', 'invalid')"
            )
            connection.commit()
    finally:
        connection.close()
    app = SimpleNamespace(identity=identity, storage_dir=str(tmp_path), config=None)
    state = recovery.load_startup_auth_state(app)
    assert not state.available
    assert state.enabled
    assert state.session_epoch is None
