# SPDX-License-Identifier: 0BSD

"""Reticulum config file validation helpers for startup repair."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import tempfile
import time

logger = logging.getLogger(__name__)


def reticulum_config_has_required_sections(config_path: str) -> bool:
    if not os.path.isfile(config_path):
        return False
    try:
        with open(config_path, encoding="utf-8") as handle:
            content = handle.read()
    except (OSError, UnicodeError):
        return False
    return "[reticulum]" in content and "[interfaces]" in content


def reticulum_config_is_parseable(config_path: str) -> bool:
    if not os.path.isfile(config_path):
        return False
    try:
        from RNS.vendor.configobj import ConfigObj

        cfg = ConfigObj(config_path)
    except Exception:
        return False
    return isinstance(cfg.get("reticulum"), dict) and isinstance(
        cfg.get("interfaces"),
        dict,
    )


def backup_reticulum_config_file(config_path: str) -> str | None:
    if not os.path.isfile(config_path):
        return None
    partial = None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        with (
            open(config_path, "rb") as original,
            tempfile.NamedTemporaryFile(
                dir=os.path.dirname(config_path) or ".",
                prefix=f"{os.path.basename(config_path)}.corrupt.{stamp}.",
                delete=False,
            ) as backup,
        ):
            partial = backup.name
            shutil.copyfileobj(original, backup)
            backup.flush()
            os.fsync(backup.fileno())
            return backup.name
    except OSError as exc:
        if partial:
            with contextlib.suppress(OSError):
                os.unlink(partial)
        logger.warning(
            "Failed to back up corrupt Reticulum config %s: %s",
            config_path,
            exc,
        )
        return None


def repair_unparseable_reticulum_config(config_path: str) -> bool:
    """Recover a malformed file without joining a network the user didn't select."""
    from RNS.vendor.configobj import ConfigObj

    config_path = os.path.realpath(config_path)
    # Recheck before repair in case the file changed. I/O errors must propagate.
    original = os.stat(config_path)
    try:
        ConfigObj(config_path, file_error=True)
    except (ValueError, SyntaxError):
        pass
    else:
        return False

    backup_path = backup_reticulum_config_file(config_path)
    if not backup_path:
        raise OSError("Cannot save a backup of the damaged Reticulum config")

    # A stock first-run configuration would enable LAN discovery. Do not
    # attach to another shared instance or enable any interface on recovery.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(config_path)) as scratch:
        tmp = os.path.join(scratch, "config")
        with open(tmp, "x", encoding="utf-8") as replacement:
            replacement.write(
                "[reticulum]\n"
                "enable_transport = False\n"
                "share_instance = No\n"
                "panic_on_interface_error = No\n"
                "[interfaces]\n",
            )
            replacement.flush()
            os.fsync(replacement.fileno())
        os.chmod(tmp, 0o600)
        current = os.stat(config_path)
        if (
            not os.path.samestat(original, current)
            or current.st_size != original.st_size
            or current.st_mtime_ns != original.st_mtime_ns
        ):
            raise OSError("Reticulum config changed during backup. Restart to retry.")
        os.replace(tmp, config_path)
    logger.warning(
        "Reticulum config repaired with interfaces disabled. "
        "Original saved at %s. Check your settings before reconnecting.",
        backup_path,
    )
    return True


def ensure_safe_reticulum_runtime_flags(config_path: str) -> bool:
    """Force runtime flags that keep Meshchat neXt alive when interfaces fail.

    Currently forces panic_on_interface_error = No so RNS does not call
    os._exit on interface faults.
    """
    from meshchatnext.src.backend.rns_startup_recovery import (
        ensure_panic_on_interface_error_disabled,
    )

    return ensure_panic_on_interface_error_disabled(config_path)
