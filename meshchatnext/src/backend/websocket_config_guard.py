# SPDX-License-Identifier: 0BSD

"""WebSocket guards for config updates and authenticated mutators.

Settings that change the HTTP security boundary must go through CSRF-protected
HTTP endpoints, not the unauthenticated config.set WebSocket message.

WebSocket upgrades enforce an allowed listener/public Host and a same-authority
Origin check. The Host allowlist prevents attacker-controlled DNS from defining
the trusted authority, while non-browser clients without an Origin keep working.
"""

from __future__ import annotations

import ipaddress
import logging
import re
from urllib.parse import urlparse

from meshchatnext.src.backend.constants import (
    WS_PUBLIC_TYPES,
    WS_RUNTIME_CONTROL_TYPES,
    WsInboundType,
)

logger = logging.getLogger(__name__)

_HOSTNAME_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_WILDCARD_BIND_HOSTS = frozenset({"0.0.0.0", "::"})  # noqa: S104 - comparison only, never used to bind a socket

WEBSOCKET_CONFIG_DENYLIST = frozenset(
    {
        "auth_enabled",
        "auth_password_hash",
        # OIDC changes the HTTP auth boundary and carries a client secret.
        "oidc_enabled",
        "oidc_issuer_url",
        "oidc_client_id",
        "oidc_client_secret",
        "oidc_display_name",
        "oidc_scopes",
        # Clearnet outbound kill-switch. Must use CSRF-protected HTTP PATCH.
        "privacy_mode_enabled",
    },
)

# Handled in websocket dispatch before WS_HANDLERS lookup.
WEBSOCKET_RUNTIME_CONTROL_TYPES = WS_RUNTIME_CONTROL_TYPES

WEBSOCKET_PUBLIC_TYPES = WS_PUBLIC_TYPES

WEBSOCKET_READ_TYPES = frozenset(
    {
        WsInboundType.NOMADNET_PAGE_ARCHIVES_GET,
        WsInboundType.NOMADNET_PAGE_ARCHIVE_LOAD,
        WsInboundType.LXMF_FORWARDING_RULES_GET,
        WsInboundType.KEYBOARD_SHORTCUTS_GET,
    },
)

WEBSOCKET_MUTATOR_TYPES = frozenset(
    {
        WsInboundType.CONFIG_SET,
        WsInboundType.KEYBOARD_SHORTCUTS_DELETE,
        WsInboundType.KEYBOARD_SHORTCUTS_SET,
        WsInboundType.LXM_GENERATE_PAPER_URI,
        WsInboundType.LXM_INGEST_URI,
        WsInboundType.LXMF_FORWARDING_RULE_ADD,
        WsInboundType.LXMF_FORWARDING_RULE_DELETE,
        WsInboundType.LXMF_FORWARDING_RULE_TOGGLE,
        WsInboundType.NOMADNET_DOWNLOAD_CANCEL,
        WsInboundType.NOMADNET_FILE_DOWNLOAD,
        WsInboundType.NOMADNET_PAGE_ARCHIVE_ADD,
        WsInboundType.NOMADNET_PAGE_ARCHIVE_FLUSH,
        WsInboundType.NOMADNET_PAGE_DOWNLOAD,
        WsInboundType.RNS_LINK_CLOSE,
        WsInboundType.RNS_LINK_IDENTIFY,
        WsInboundType.RNS_LINK_OPEN,
        WsInboundType.RNS_LINK_REQUEST,
        WsInboundType.RNS_LINK_SEND,
    },
)


def websocket_type_requires_auth(msg_type: str) -> bool:
    # Fail closed: only explicitly public types skip the session check.
    # New handlers land in the registry without touching this file, so an
    # unknown type must not silently run unauthenticated.
    if msg_type in WEBSOCKET_PUBLIC_TYPES:
        return False
    return True


def _canonical_hostname(value: str) -> str | None:
    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text or any(char.isspace() for char in text) or "\\" in text:
        return None
    try:
        return ipaddress.ip_address(text).compressed.lower()
    except ValueError:
        pass

    text = text.rstrip(".")
    try:
        ascii_host = text.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if not ascii_host or len(ascii_host) > 253:
        return None
    labels = ascii_host.split(".")
    if any(_HOSTNAME_LABEL_RE.fullmatch(label) is None for label in labels):
        return None
    return ascii_host


def _authority_host_port(authority: str, default_port: int) -> tuple[str, int] | None:
    try:
        text = authority.strip()
        if not text or any(char.isspace() for char in text) or "\\" in text:
            return None
        parsed = urlparse(f"//{text}")
        if (
            parsed.username
            or parsed.password
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            return None
        host = _canonical_hostname(parsed.hostname or "")
        port = parsed.port
    except ValueError:
        return None
    if not host:
        return None
    return host, port if port is not None else default_port


def _effective_request_authority(
    request,
    trusted_proxy_cidrs: str | None,
) -> tuple[str, int]:
    """Return the one authority that is authoritative for this request hop."""
    default_port = 443 if request.scheme == "https" else 80
    authority = request.host
    if not trusted_proxy_cidrs:
        return authority, default_port

    remote = (request.remote or "").strip()
    if not remote:
        return authority, default_port

    from meshchatnext.src.backend.ip_allowlist import client_ip_allowed

    if not client_ip_allowed(remote, trusted_proxy_cidrs):
        return authority, default_port

    proxy_port = _trusted_proxy_default_port(request)
    if proxy_port is not None:
        default_port = proxy_port
    forwarded_host = request.headers.get("X-Forwarded-Host")
    if forwarded_host:
        # A trusted proxy's public authority is authoritative. Do not fall
        # back to Host after accepting X-Forwarded-Host: the two values can be
        # attacker-controlled differently at a permissive proxy.
        authority = forwarded_host.split(",")[0].strip()
    return authority, default_port


def _configured_public_hostnames(value: str | None) -> frozenset[str]:
    hosts: set[str] = set()
    for item in re.split(r"[,;\s]+", value or ""):
        if not item:
            continue
        parsed = _authority_host_port(item, 0)
        host = parsed[0] if parsed is not None else _canonical_hostname(item)
        if host is not None:
            hosts.add(host)
    return frozenset(hosts)


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _is_loopback_hostname(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def websocket_request_host_allowed(
    request,
    *,
    listen_host: str | None,
    allowed_public_hosts: str | None = None,
    trusted_proxy_cidrs: str | None = None,
) -> bool:
    """Require the effective request host to come from a non-attacker source.

    A direct listener address is an implicit allowlist entry. Wildcard binds
    additionally accept literal IP addresses and localhost because those names
    cannot be redirected through attacker-controlled DNS. Deployments using a
    public DNS name must opt it in explicitly.
    """
    authority, default_port = _effective_request_authority(
        request,
        trusted_proxy_cidrs,
    )
    parsed_authority = _authority_host_port(authority, default_port)
    if parsed_authority is None:
        return False
    request_host, _ = parsed_authority

    if request_host in _configured_public_hostnames(allowed_public_hosts):
        return True

    configured_listener = _canonical_hostname((listen_host or "127.0.0.1").strip())
    if configured_listener in _WILDCARD_BIND_HOSTS:
        allowed = _is_ip_literal(request_host) or request_host == "localhost"
    elif configured_listener and _is_loopback_hostname(configured_listener):
        allowed = _is_loopback_hostname(request_host)
    else:
        allowed = bool(configured_listener and request_host == configured_listener)

    if not allowed:
        logger.warning(
            "Rejected WebSocket upgrade with untrusted Host %r (listener %r)",
            authority,
            listen_host,
        )
    return allowed


def _trusted_proxy_default_port(request) -> int | None:
    """Client-facing port asserted by a trusted reverse proxy.

    TLS-terminating proxies leave request.scheme as http even when the browser
    connected over https, so the default port for authority comparison must
    come from X-Forwarded-Port or X-Forwarded-Proto rather than the socket.
    """
    forwarded_port = request.headers.get("X-Forwarded-Port")
    if forwarded_port:
        try:
            port = int(forwarded_port.split(",")[0].strip())
        except ValueError:
            port = 0
        if 1 <= port <= 65535:
            return port
    forwarded_proto = request.headers.get("X-Forwarded-Proto")
    if forwarded_proto:
        scheme = forwarded_proto.split(",")[0].strip().lower()
        if scheme == "https":
            return 443
        if scheme == "http":
            return 80
    return None


def websocket_origin_allowed(request, trusted_proxy_cidrs: str | None = None) -> bool:
    """Return True when the WebSocket upgrade Origin matches the request authority.

    Requests without an Origin header are allowed so local non-browser tooling
    keeps working. Browsers always send Origin on cross-site handshakes, which
    is what makes this an effective cross-site hijacking defense. When the
    direct peer is a trusted reverse proxy, X-Forwarded-Host is accepted as
    the public authority, and X-Forwarded-Port / X-Forwarded-Proto supply the
    client-facing port for authorities that omit it.
    """
    origin = request.headers.get("Origin")
    if origin is None or not origin.strip():
        return True
    try:
        parsed = urlparse(origin.strip())
        if parsed.scheme not in ("http", "https"):
            return False
        if (
            parsed.username
            or parsed.password
            or parsed.path
            or parsed.params
            or parsed.query
            or parsed.fragment
        ):
            return False
        origin_port = parsed.port
    except ValueError:
        return False
    origin_host = _canonical_hostname(parsed.hostname or "")
    if not origin_host:
        return False
    if origin_port is None:
        origin_port = 443 if parsed.scheme == "https" else 80

    authority, default_port = _effective_request_authority(
        request,
        trusted_proxy_cidrs,
    )
    parsed_authority = _authority_host_port(authority, default_port)
    if parsed_authority == (origin_host, origin_port):
        return True
    logger.warning(
        "Rejected WebSocket upgrade with mismatched Origin %r (Host %r)",
        origin,
        request.host,
    )
    return False


def sanitize_websocket_config_update(config: object) -> dict:
    """Return a copy of *config* with security-sensitive keys removed."""
    if not isinstance(config, dict):
        return {}

    sanitized = dict(config)
    removed = [key for key in WEBSOCKET_CONFIG_DENYLIST if key in sanitized]
    for key in removed:
        del sanitized[key]

    if removed:
        logger.warning(
            "Ignored security-sensitive config keys over WebSocket: %s",
            ", ".join(sorted(removed)),
        )

    return sanitized
