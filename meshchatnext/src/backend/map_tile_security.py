# SPDX-License-Identifier: 0BSD

"""Security boundary for server-side raster tile downloads."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

from aiohttp.abc import AbstractResolver

MAX_TILE_RESPONSE_BYTES = 5 * 1024 * 1024
_MAX_TILE_TEMPLATE_LENGTH = 4096
_ALLOWED_TEMPLATE_FIELDS = frozenset({"z", "x", "y", "r", "s"})
_REQUIRED_TEMPLATE_FIELDS = frozenset({"z", "x", "y"})
_TEMPLATE_FIELD_RE = re.compile(r"\{([^{}]+)\}")
_NAT64_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)
_IMAGE_CONTENT_TYPES = frozenset({"image/jpeg", "image/jpg", "image/png", "image/webp"})


class MapTileSecurityError(ValueError):
    """Raised when a tile template or response violates the export policy."""


@dataclass(frozen=True)
class _ParsedTileUrl:
    value: str
    scheme: str
    host: str
    port: int
    literal_address: ipaddress.IPv4Address | ipaddress.IPv6Address | None


@dataclass(frozen=True)
class _ResolvedAddress:
    family: int
    address: str


def _is_public_unicast(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    if (
        not address.is_global
        or address.is_link_local
        or address.is_loopback
        or address.is_multicast
        or address.is_private
        or address.is_reserved
        or address.is_unspecified
    ):
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return _is_public_unicast(address.ipv4_mapped)
        if address.sixtofour is not None:
            return _is_public_unicast(address.sixtofour)
        if address.teredo is not None:
            server, client = address.teredo
            return _is_public_unicast(server) and _is_public_unicast(client)
        for network in _NAT64_NETWORKS:
            if address in network:
                embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
                return _is_public_unicast(embedded)
    return True


def _canonical_host(
    raw_host: str,
) -> tuple[str, ipaddress.IPv4Address | ipaddress.IPv6Address | None]:
    candidate = raw_host.rstrip(".")
    try:
        literal_address = ipaddress.ip_address(candidate)
        return literal_address.compressed, literal_address
    except ValueError:
        try:
            return candidate.encode("idna").decode("ascii").lower(), None
        except UnicodeError as error:
            raise MapTileSecurityError("Map tile server host is invalid") from error


def _parse_tile_url(
    value: object,
    *,
    allow_subdomain_template: bool = False,
) -> _ParsedTileUrl:
    if not isinstance(value, str):
        raise MapTileSecurityError("Map tile server URL must be a string")
    value = value.strip()
    if not value or len(value) > _MAX_TILE_TEMPLATE_LENGTH:
        raise MapTileSecurityError("Map tile server URL is empty or too long")
    if "\\" in value or any(
        char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value
    ):
        raise MapTileSecurityError("Map tile server URL contains invalid characters")

    parsed_value = value
    try:
        template_parts = urlsplit(value)
        template_host = template_parts.hostname or ""
        if "{" in template_parts.netloc or "}" in template_parts.netloc:
            host_labels = template_host.split(".")
            if (
                not allow_subdomain_template
                or host_labels.count("{s}") != 1
                or any(
                    "{" in label or "}" in label
                    for label in host_labels
                    if label != "{s}"
                )
            ):
                raise MapTileSecurityError(
                    "Map tile server host has unsupported template fields"
                )
            parsed_value = value.replace("{s}", "a")

        parts = urlsplit(parsed_value)
        port = parts.port
        raw_host = parts.hostname
    except MapTileSecurityError:
        raise
    except (AttributeError, TypeError, ValueError) as error:
        raise MapTileSecurityError("Map tile server URL is invalid") from error

    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.netloc or not raw_host:
        raise MapTileSecurityError("Map tile server URL must use HTTP or HTTPS")
    if parts.username is not None or parts.password is not None:
        raise MapTileSecurityError("Map tile server URL must not contain credentials")
    if parts.fragment:
        raise MapTileSecurityError("Map tile server URL must not contain a fragment")
    if "%" in parts.netloc or "{" in parts.netloc or "}" in parts.netloc:
        raise MapTileSecurityError("Map tile server host must be a literal host name")
    if port is not None and not 1 <= port <= 65535:
        raise MapTileSecurityError("Map tile server port is invalid")

    host, literal_address = _canonical_host(raw_host)
    if not host:
        raise MapTileSecurityError("Map tile server host is invalid")
    if host == "localhost" or host.endswith(".localhost"):
        raise MapTileSecurityError(
            "Map tile server must resolve only to public network addresses"
        )

    if literal_address is not None and not _is_public_unicast(literal_address):
        raise MapTileSecurityError(
            "Map tile server must resolve only to public network addresses"
        )

    return _ParsedTileUrl(
        value=value,
        scheme=scheme,
        host=host,
        port=port or (443 if scheme == "https" else 80),
        literal_address=literal_address,
    )


@dataclass(frozen=True)
class TileServerTemplate:
    value: str
    scheme: str
    host: str
    port: int
    literal_address: ipaddress.IPv4Address | ipaddress.IPv6Address | None

    def render(self, z: int, x: int, y: int) -> str:
        rendered = (
            self.value.replace("{z}", str(z))
            .replace("{x}", str(x))
            .replace("{y}", str(y))
            .replace("{r}", "")
            .replace("{s}", "a")
        )
        if "{" in rendered or "}" in rendered:
            raise MapTileSecurityError("Map tile server URL has unresolved fields")
        parsed = _parse_tile_url(rendered)
        if (
            parsed.scheme != self.scheme
            or parsed.host != self.host
            or parsed.port != self.port
        ):
            raise MapTileSecurityError("Map tile request changed the validated origin")
        return rendered


def validate_tile_server_template(value: object) -> TileServerTemplate:
    """Validate URL syntax and fields without performing network activity."""
    parsed = _parse_tile_url(value, allow_subdomain_template=True)
    fields = _TEMPLATE_FIELD_RE.findall(parsed.value)
    if "s" in fields and (
        fields.count("s") != 1 or "{s}" not in urlsplit(parsed.value).netloc
    ):
        raise MapTileSecurityError("Subdomain substitution requires one host label")
    without_fields = _TEMPLATE_FIELD_RE.sub("", parsed.value)
    if "{" in without_fields or "}" in without_fields:
        raise MapTileSecurityError("Map tile server URL has malformed fields")
    unknown = set(fields) - _ALLOWED_TEMPLATE_FIELDS
    if unknown:
        raise MapTileSecurityError("Map tile server URL has unsupported fields")
    if not _REQUIRED_TEMPLATE_FIELDS.issubset(fields):
        raise MapTileSecurityError("Map tile server URL must include {z}, {x}, and {y}")
    return TileServerTemplate(
        value=parsed.value,
        scheme=parsed.scheme,
        host=parsed.host,
        port=parsed.port,
        literal_address=parsed.literal_address,
    )


class PinnedTileResolver(AbstractResolver):
    """Resolve one validated origin to an immutable public address set."""

    def __init__(
        self,
        host: str,
        port: int,
        addresses: tuple[_ResolvedAddress, ...],
    ) -> None:
        self._host = host
        self._port = port
        self._addresses = addresses

    async def resolve(self, host, port=0, family=socket.AF_INET):
        try:
            canonical_host, _ = _canonical_host(host)
        except (AttributeError, MapTileSecurityError) as error:
            raise OSError("Tile request host is invalid") from error
        if canonical_host != self._host or port != self._port:
            raise OSError("Tile request changed the validated origin")
        matches = [
            address
            for address in self._addresses
            if family in (socket.AF_UNSPEC, address.family)
        ]
        if not matches:
            raise OSError("No validated tile address matches the requested family")
        return [
            {
                "hostname": host,
                "host": address.address,
                "port": port,
                "family": address.family,
                "proto": socket.IPPROTO_TCP,
                "flags": socket.AI_NUMERICHOST,
            }
            for address in matches
        ]

    async def close(self) -> None:
        """Release resolver resources."""
        self._addresses = ()


@dataclass(frozen=True)
class ResolvedTileServer:
    template: TileServerTemplate
    resolver: PinnedTileResolver

    def render(self, z: int, x: int, y: int) -> str:
        return self.template.render(z, x, y)


async def resolve_public_tile_server(value: object) -> ResolvedTileServer:
    """Resolve a template once and pin every request to public addresses."""
    template = validate_tile_server_template(value)
    if template.literal_address is not None:
        family = (
            socket.AF_INET
            if isinstance(template.literal_address, ipaddress.IPv4Address)
            else socket.AF_INET6
        )
        addresses = (_ResolvedAddress(family, template.literal_address.compressed),)
    else:
        loop = asyncio.get_running_loop()
        try:
            infos = await asyncio.wait_for(
                loop.getaddrinfo(
                    template.host,
                    template.port,
                    family=socket.AF_UNSPEC,
                    type=socket.SOCK_STREAM,
                    proto=socket.IPPROTO_TCP,
                ),
                timeout=5,
            )
        except TimeoutError as error:
            raise MapTileSecurityError(
                "Map tile server DNS lookup timed out"
            ) from error
        except OSError as error:
            raise MapTileSecurityError(
                "Map tile server host could not be resolved"
            ) from error

        resolved = {}
        for family, _socktype, _proto, _canonname, sockaddr in infos:
            if family not in (socket.AF_INET, socket.AF_INET6):
                continue
            try:
                address = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
            except (AttributeError, ValueError) as error:
                raise MapTileSecurityError(
                    "Map tile server returned an invalid network address"
                ) from error
            if not _is_public_unicast(address):
                raise MapTileSecurityError(
                    "Map tile server must resolve only to public network addresses"
                )
            resolved[(family, address.compressed)] = _ResolvedAddress(
                family,
                address.compressed,
            )
        if not resolved:
            raise MapTileSecurityError("Map tile server has no usable public address")
        addresses = tuple(resolved.values())

    return ResolvedTileServer(
        template=template,
        resolver=PinnedTileResolver(template.host, template.port, addresses),
    )


def _has_matching_image_signature(content_type: str, data: bytes) -> bool:
    if content_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )
    if content_type in {"image/jpeg", "image/jpg"}:
        return data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
    if content_type == "image/webp":
        return (
            len(data) >= 12
            and data.startswith(b"RIFF")
            and data[8:12] == b"WEBP"
            and int.from_bytes(data[4:8], "little") + 8 == len(data)
        )
    return False


async def read_limited_tile_response(response) -> bytes:
    """Read one unencoded raster response within the per-tile byte limit."""
    content_encoding = response.headers.get("Content-Encoding", "").strip().lower()
    if content_encoding not in {"", "identity"}:
        raise MapTileSecurityError("Compressed map tile responses are not supported")
    content_type = response.headers.get("Content-Type", "").partition(";")[0]
    content_type = content_type.strip().lower()
    if content_type not in _IMAGE_CONTENT_TYPES:
        raise MapTileSecurityError("Map tile response is not a supported raster image")

    content_length = response.headers.get("Content-Length")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except (TypeError, ValueError) as error:
            raise MapTileSecurityError("Map tile response length is invalid") from error
        if declared_length < 0 or declared_length > MAX_TILE_RESPONSE_BYTES:
            raise MapTileSecurityError("Map tile response exceeds the size limit")

    chunks = []
    size = 0
    async for chunk in response.content.iter_chunked(64 * 1024):
        size += len(chunk)
        if size > MAX_TILE_RESPONSE_BYTES:
            raise MapTileSecurityError("Map tile response exceeds the size limit")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not _has_matching_image_signature(content_type, data):
        raise MapTileSecurityError("Map tile response has an invalid image signature")
    return data
