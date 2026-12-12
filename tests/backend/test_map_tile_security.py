# SPDX-License-Identifier: 0BSD

import socket
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from meshchatnext.src.backend import map_manager as map_manager_module
from meshchatnext.src.backend import map_tile_security
from meshchatnext.src.backend.map_manager import TRANSPARENT_TILE, MapManager
from meshchatnext.src.backend.map_tile_security import (
    MapTileSecurityError,
    read_limited_tile_response,
    resolve_public_tile_server,
    validate_tile_server_template,
)
from meshchatnext.src.backend.privacy_mode import OutboundHttpBlockedError

PUBLIC_TEMPLATE = "https://tiles.example.org/{z}/{x}/{y}.png"
PNG_TILE = TRANSPARENT_TILE


def test_public_raster_templates_preserve_supported_fields():
    osm = validate_tile_server_template(
        "  https://tile.openstreetmap.org/{z}/{x}/{y}.png  "
    )
    assert osm.value == "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    assert osm.render(3, 4, 5) == "https://tile.openstreetmap.org/3/4/5.png"

    carto = validate_tile_server_template(
        "https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png"
    )
    assert carto.render(3, 4, 5).endswith("/3/4/5.png")

    subdomain = validate_tile_server_template(
        "https://{s}.tile.example.org/{z}/{x}/{y}.png"
    )
    assert subdomain.value.startswith("https://{s}.")
    assert subdomain.render(3, 4, 5).startswith("https://a.tile.example.org/")


@pytest.mark.parametrize(
    "template",
    [
        None,
        "file:///etc/passwd?z={z}&x={x}&y={y}",
        "https://user:password@example.org/{z}/{x}/{y}.png",
        "https://{z}.example.org/{z}/{x}/{y}.png",
        "https://{s}.example.org/{z}/{x}/{y}.png?sub={s}",
        "https://example.org/{z}/{x}/{y}.png?sub={s}",
        "https://example.org/{z}/{x}.png",
        "https://example.org/{z}/{x}/{y}/{s}.png",
        "https://%31%32%37.0.0.1/{z}/{x}/{y}.png",
        "https://example.org\\@127.0.0.1/{z}/{x}/{y}.png",
        "https://localhost/{z}/{x}/{y}.png",
    ],
)
def test_malformed_or_ambiguous_templates_are_rejected(template):
    with pytest.raises(MapTileSecurityError):
        validate_tile_server_template(template)


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "[::1]",
        "[fe80::1]",
        "[fd00:ec2::254]",
        "[::ffff:127.0.0.1]",
        "[64:ff9b::7f00:1]",
        "[2002:7f00:1::]",
    ],
)
def test_literal_nonpublic_destinations_are_rejected(host):
    with pytest.raises(MapTileSecurityError, match="public network"):
        validate_tile_server_template(f"http://{host}/{{z}}/{{x}}/{{y}}.png")


class _FakeResolverLoop:
    def __init__(self, infos):
        self.infos = infos

    async def getaddrinfo(self, *_args, **_kwargs):
        return self.infos


@pytest.mark.parametrize(
    ("family", "sockaddr"),
    [
        (socket.AF_INET, ("127.0.0.1", 443)),
        (socket.AF_INET, ("169.254.169.254", 443)),
        (socket.AF_INET6, ("::1", 443, 0, 0)),
        (socket.AF_INET6, ("fd00:ec2::254", 443, 0, 0)),
    ],
)
@pytest.mark.asyncio
async def test_dns_with_any_private_answer_is_rejected(
    monkeypatch,
    family,
    sockaddr,
):
    infos = [
        (
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            ("93.184.216.34", 443),
        ),
        (
            family,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            sockaddr,
        ),
    ]
    monkeypatch.setattr(
        map_tile_security.asyncio,
        "get_running_loop",
        lambda: _FakeResolverLoop(infos),
    )
    with pytest.raises(MapTileSecurityError, match="public network"):
        await resolve_public_tile_server(PUBLIC_TEMPLATE)


@pytest.mark.asyncio
async def test_dns_answers_are_pinned_for_requests(monkeypatch):
    infos = [
        (
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            ("93.184.216.34", 443),
        )
    ]
    monkeypatch.setattr(
        map_tile_security.asyncio,
        "get_running_loop",
        lambda: _FakeResolverLoop(infos),
    )
    server = await resolve_public_tile_server(PUBLIC_TEMPLATE)
    resolved = await server.resolver.resolve(
        "tiles.example.org",
        443,
        socket.AF_UNSPEC,
    )
    assert [entry["host"] for entry in resolved] == ["93.184.216.34"]
    with pytest.raises(OSError, match="validated origin"):
        await server.resolver.resolve("127.0.0.1", 443, socket.AF_UNSPEC)


class _ChunkedContent:
    def __init__(self, chunks):
        self.chunks = chunks

    async def iter_chunked(self, _size):
        for chunk in self.chunks:
            yield chunk


class _TileResponse:
    def __init__(
        self,
        data,
        content_type="image/png",
        status=200,
        content_encoding="",
    ):
        self.status = status
        self.headers = {
            "Content-Encoding": content_encoding,
            "Content-Type": content_type,
            "Content-Length": str(len(data)),
        }
        self.content = _ChunkedContent([data])


@pytest.mark.asyncio
async def test_limited_reader_preserves_valid_png_tiles():
    response = _TileResponse(PNG_TILE, "image/png; charset=binary")
    assert await read_limited_tile_response(response) == PNG_TILE


@pytest.mark.asyncio
async def test_limited_reader_rejects_oversized_tiles(monkeypatch):
    monkeypatch.setattr(map_tile_security, "MAX_TILE_RESPONSE_BYTES", 8)
    response = _TileResponse(b"123456789")
    with pytest.raises(MapTileSecurityError, match="size limit"):
        await read_limited_tile_response(response)


@pytest.mark.asyncio
async def test_limited_reader_rejects_nonimages_and_mismatched_signatures():
    with pytest.raises(MapTileSecurityError, match="raster image"):
        await read_limited_tile_response(_TileResponse(PNG_TILE, "text/plain"))
    with pytest.raises(MapTileSecurityError, match="image signature"):
        await read_limited_tile_response(_TileResponse(b"not a png", "image/png"))
    with pytest.raises(MapTileSecurityError, match="Compressed"):
        await read_limited_tile_response(
            _TileResponse(PNG_TILE, "image/png", content_encoding="gzip")
        )


class _RequestContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *_args):
        return False


class _FakeSession:
    def __init__(self):
        self.request_kwargs = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def get(self, _url, **kwargs):
        self.request_kwargs = kwargs
        return _RequestContext(_TileResponse(b"", status=302))


def _map_config(privacy_values):
    config = MagicMock()
    config.privacy_mode_enabled.get.side_effect = privacy_values
    return config


async def _resolved_server(_value):
    return SimpleNamespace(
        resolver=object(),
        render=lambda z, x, y: f"https://tiles.example.org/{z}/{x}/{y}.png",
    )


async def _no_sleep(_seconds):
    return None


@pytest.mark.asyncio
async def test_export_requests_do_not_follow_redirects(monkeypatch, tmp_path):
    session = _FakeSession()
    monkeypatch.setattr(
        map_manager_module,
        "resolve_public_tile_server",
        _resolved_server,
    )
    monkeypatch.setattr(map_manager_module.aiohttp, "TCPConnector", MagicMock())
    monkeypatch.setattr(
        map_manager_module.aiohttp,
        "ClientSession",
        lambda **_kwargs: session,
    )
    monkeypatch.setattr(map_manager_module.asyncio, "sleep", _no_sleep)
    manager = MapManager(_map_config([False, False]), str(tmp_path))

    await manager._export_download_tiles(
        "export-id",
        [(1, 0, 0)],
        PUBLIC_TEMPLATE,
        MagicMock(),
        MagicMock(),
        1,
    )

    assert session.request_kwargs["allow_redirects"] is False


@pytest.mark.asyncio
async def test_export_worker_rechecks_privacy_before_request(monkeypatch, tmp_path):
    session = _FakeSession()
    monkeypatch.setattr(
        map_manager_module,
        "resolve_public_tile_server",
        _resolved_server,
    )
    monkeypatch.setattr(map_manager_module.aiohttp, "TCPConnector", MagicMock())
    monkeypatch.setattr(
        map_manager_module.aiohttp,
        "ClientSession",
        lambda **_kwargs: session,
    )
    monkeypatch.setattr(map_manager_module.asyncio, "sleep", _no_sleep)
    manager = MapManager(_map_config([False, True]), str(tmp_path))

    with pytest.raises(OutboundHttpBlockedError):
        await manager._export_download_tiles(
            "export-id",
            [(1, 0, 0)],
            PUBLIC_TEMPLATE,
            MagicMock(),
            MagicMock(),
            1,
        )


@pytest.mark.asyncio
async def test_config_update_rejects_private_tile_url_without_persisting(mock_app):
    original = mock_app.config.map_tile_server_url.get()
    with pytest.raises(MapTileSecurityError, match="public network"):
        await mock_app.update_config(
            {"map_tile_server_url": "http://127.0.0.1/{z}/{x}/{y}.png"}
        )
    assert mock_app.config.map_tile_server_url.get() == original


@pytest.mark.asyncio
async def test_config_update_preserves_public_tile_template(mock_app):
    original = mock_app.config.map_tile_server_url.get()
    try:
        await mock_app.update_config({"map_tile_server_url": f" {PUBLIC_TEMPLATE} "})
        assert mock_app.config.map_tile_server_url.get() == PUBLIC_TEMPLATE
    finally:
        mock_app.config.map_tile_server_url.set(original)
