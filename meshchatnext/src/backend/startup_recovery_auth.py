# SPDX-License-Identifier: 0BSD

"""Authentication state available while the identity context is not running."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from aiohttp_session import get_session

from meshchatnext.src.backend.demo_mode import auth_bypass_from_env
from meshchatnext.src.backend.oidc import load_oidc_settings, oidc_ready

_AUTH_CONFIG_KEYS = (
    "auth_enabled",
    "auth_password_hash",
    "auth_session_epoch",
    "oidc_enabled",
    "oidc_issuer_url",
    "oidc_client_id",
    "oidc_display_name",
    "oidc_scopes",
)


@dataclass(frozen=True)
class StartupAuthState:
    available: bool
    enabled: bool
    identity_hash: str | None
    session_epoch: int | None
    password_set: bool
    oidc_enabled: bool
    oidc_display_name: str | None


class _SnapshotValue:
    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value


class _ConfigSnapshot:
    """Minimal ConfigManager-shaped view used by load_oidc_settings."""

    def __init__(self, values: dict[str, str]):
        self.oidc_enabled = _SnapshotValue(_stored_bool(values.get("oidc_enabled")))
        self.oidc_issuer_url = _SnapshotValue(values.get("oidc_issuer_url"))
        self.oidc_client_id = _SnapshotValue(values.get("oidc_client_id"))
        self.oidc_client_secret = _SnapshotValue(None)
        self.oidc_display_name = _SnapshotValue(values.get("oidc_display_name"))
        self.oidc_scopes = _SnapshotValue(values.get("oidc_scopes"))


def _stored_bool(value: str | None) -> bool:
    return isinstance(value, str) and value.strip().lower() == "true"


def _startup_identity(app):
    return app.identity or getattr(app, "_pending_identity", None)


def _identity_hash(app) -> str | None:
    identity = _startup_identity(app)
    value = getattr(identity, "hash", None)
    if isinstance(value, (bytes, bytearray)) and value:
        return bytes(value).hex()
    return None


def _unavailable_state(identity_hash: str | None) -> StartupAuthState:
    # Unknown persisted auth state must fail closed for privileged recovery.
    return StartupAuthState(
        available=False,
        enabled=True,
        identity_hash=identity_hash,
        session_epoch=None,
        password_set=False,
        oidc_enabled=False,
        oidc_display_name=None,
    )


def _state_from_live_config(app, identity_hash: str) -> StartupAuthState | None:
    config = app.config
    if config is None:
        return None
    try:
        settings = load_oidc_settings(config)
        return StartupAuthState(
            available=True,
            enabled=bool(app.auth_enabled),
            identity_hash=identity_hash,
            session_epoch=int(config.auth_session_epoch.get() or 0),
            password_set=config.auth_password_hash.get() is not None,
            oidc_enabled=oidc_ready(settings),
            oidc_display_name=settings.display_name,
        )
    except Exception:
        # A partially initialized context can expose config before it is readable.
        return None


def _read_stored_auth_config(app, identity_hash: str) -> dict[str, str] | None:
    database_path = os.path.join(
        app.storage_dir,
        "identities",
        identity_hash,
        "database.db",
    )
    if not os.path.isfile(database_path):
        return None

    placeholders = ", ".join("?" for _ in _AUTH_CONFIG_KEYS)
    uri = Path(database_path).absolute().as_uri() + "?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=1.0) as connection:
            rows = connection.execute(
                f"SELECT key, value FROM config WHERE key IN ({placeholders})",
                _AUTH_CONFIG_KEYS,
            ).fetchall()
    except (OSError, sqlite3.Error):
        return None
    return {str(key): str(value) for key, value in rows if value is not None}


def load_startup_auth_state(app) -> StartupAuthState:
    """Load effective auth state without requiring a running identity context."""
    identity_hash = _identity_hash(app)
    if identity_hash is None:
        return _unavailable_state(None)

    if auth_bypass_from_env():
        return StartupAuthState(
            available=True,
            enabled=False,
            identity_hash=identity_hash,
            session_epoch=0,
            password_set=False,
            oidc_enabled=False,
            oidc_display_name=None,
        )

    live = _state_from_live_config(app, identity_hash)
    if live is not None:
        return live

    values = _read_stored_auth_config(app, identity_hash)
    if values is None:
        return _unavailable_state(identity_hash)

    epoch_raw = values.get("auth_session_epoch")
    try:
        session_epoch = int(epoch_raw) if epoch_raw is not None else 0
    except (TypeError, ValueError):
        return _unavailable_state(identity_hash)

    oidc_settings = load_oidc_settings(_ConfigSnapshot(values))
    oidc_enabled = oidc_ready(oidc_settings)
    enabled = bool(
        getattr(app, "auth_enabled_initial", False)
        or _stored_bool(values.get("auth_enabled"))
        or oidc_enabled
    )
    return StartupAuthState(
        available=True,
        enabled=enabled,
        identity_hash=identity_hash,
        session_epoch=session_epoch,
        password_set="auth_password_hash" in values,
        oidc_enabled=oidc_enabled,
        oidc_display_name=oidc_settings.display_name,
    )


async def startup_session_is_authorized(request, state: StartupAuthState) -> bool:
    """Validate an encrypted session against startup-safe identity auth state."""
    if (
        not state.available
        or not state.enabled
        or state.identity_hash is None
        or state.session_epoch is None
    ):
        return False
    try:
        session = await get_session(request)
    except Exception:
        return False
    return bool(
        session.get("authenticated") is True
        and session.get("identity_hash") == state.identity_hash
        and session.get("session_epoch") == state.session_epoch
    )
