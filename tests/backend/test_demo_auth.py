# SPDX-License-Identifier: 0BSD

"""Reference: auth bypass env and demo password seeding."""

from __future__ import annotations

import os
from unittest.mock import patch

import bcrypt
import pytest

from meshchatnext.meshchat import _hash_auth_bootstrap_password
from meshchatnext.src.env_config import MeshchatEnv


def test_auth_bypass_disables_auth_enabled(mock_app):
    with patch.dict(os.environ, {"MESHCHAT_AUTH_BYPASS": "1"}, clear=False):
        mock_app.auth_enabled_initial = True
        mock_app.config.auth_enabled.set(True)
        assert mock_app.auth_enabled is False


def test_demo_mode_seeds_password_hash(mock_app):
    mock_app.demo_mode = True
    mock_app.auth_enabled_initial = True
    mock_app.config.auth_password_hash.set(None)
    with patch.dict(os.environ, {"MESHCHAT_DEMO_AUTH_PASSWORD": "demo"}, clear=False):
        mock_app._apply_demo_mode_runtime()
    stored = mock_app.config.auth_password_hash.get()
    assert stored is not None
    assert bcrypt.checkpw(b"demo", stored.encode("utf-8"))


def test_auth_password_env_seeds_auth_before_setup(mock_app):
    password = "cluster-secret-password"
    with patch.dict(os.environ, {"MESHCHAT_AUTH_PASSWORD": password}, clear=False):
        assert MeshchatEnv.load().auth_password == password

    mock_app.auth_enabled_initial = True
    mock_app._auth_bootstrap_password_hash = _hash_auth_bootstrap_password(password)
    mock_app.config.auth_enabled.set(False)
    mock_app.config.auth_password_hash.set(None)
    mock_app._apply_auth_bootstrap_runtime()

    stored = mock_app.config.auth_password_hash.get()
    assert mock_app.config.auth_enabled.get() is True
    assert stored is not None
    assert bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))


def test_auth_password_env_preserves_existing_password(mock_app):
    existing = bcrypt.hashpw(b"operator-password", bcrypt.gensalt()).decode("utf-8")
    mock_app._auth_bootstrap_password_hash = _hash_auth_bootstrap_password(
        "cluster-secret-password",
    )
    mock_app.config.auth_password_hash.set(existing)
    mock_app._apply_auth_bootstrap_runtime()
    assert mock_app.config.auth_password_hash.get() == existing


def test_auth_password_env_rejects_short_secret():
    with pytest.raises(ValueError, match="at least 8 characters"):
        _hash_auth_bootstrap_password("short")
