# SPDX-License-Identifier: 0BSD
"""Temporary listener conflicts must not disable a valid saved interface."""

import errno
import socket

import pytest
from RNS.vendor.configobj import ConfigObj

from meshchatnext.src.backend import rns_startup_recovery as recovery


@pytest.fixture
def saved_listener(tmp_path, monkeypatch):
    path = tmp_path / "config"
    path.write_text(
        "[reticulum]\npanic_on_interface_error = No\n[interfaces]\n"
        "[[Listener]]\ntype = TCPServerInterface\ninterface_enabled = true\n"
        "listen_ip = 127.0.0.1\nlisten_port = 44242\n"
        "[[Other]]\ntype = TCPClientInterface\ninterface_enabled = true\n"
        "target_host = 127.0.0.1\ntarget_port = 4242\n"
    )
    monkeypatch.setattr(
        recovery, "_TRANSIENT_BIND_RETRY_DELAYS", (0.01, 0.01, 0.01), raising=False
    )
    return tmp_path, path


def test_real_transient_busy_socket_keeps_the_saved_listener_enabled(saved_listener):
    root, config = saved_listener
    occupied = socket.socket()
    occupied.bind(("127.0.0.1", 0))
    occupied.listen()
    address = occupied.getsockname()
    saved = ConfigObj(str(config))
    saved["interfaces"]["Listener"]["listen_port"] = str(address[1])
    saved.write()
    original = config.read_bytes()
    attempts = []
    listener = None

    def construct():
        assert ConfigObj(str(config))["interfaces"]["Listener"].as_bool(
            "interface_enabled"
        )
        attempts.append(True)
        candidate = socket.socket()
        try:
            candidate.bind(address)
            candidate.listen()
        except OSError as error:
            candidate.close()
            assert error.errno == errno.EADDRINUSE
            occupied.close()  # The retiring process releases the original listener.
            raise OSError(
                errno.EADDRINUSE,
                'The interface "Listener" could not be created: Address already in use',
            ) from error
        return candidate

    try:
        listener = recovery.create_reticulum_with_recovery(
            str(root), construct=construct
        )
        assert len(attempts) == 2
        assert listener.getsockname() == address
        assert config.read_bytes() == original
        assert recovery.consume_recovery_report(str(root)) == []
    finally:
        occupied.close()
        if listener is not None:
            listener.close()


def test_wrapped_rns_bind_error_keeps_the_original_configuration(saved_listener):
    import RNS

    root, config = saved_listener
    original = config.read_bytes()
    attempts = []
    recovery.install_rns_panic_containment(force=True)

    def construct():
        assert ConfigObj(str(config))["interfaces"]["Listener"].as_bool(
            "interface_enabled"
        )
        attempts.append(True)
        if len(attempts) == 1:
            RNS.log('The interface "Listener" could not be created.', RNS.LOG_ERROR)
            RNS.log("OSError: [Errno 98] Address already in use", RNS.LOG_ERROR)
            RNS.panic()
        return "ready"

    assert (
        recovery.create_reticulum_with_recovery(str(root), construct=construct)
        == "ready"
    )
    assert len(attempts) == 2
    assert config.read_bytes() == original


def test_persistent_busy_port_still_reaches_bounded_recovery(saved_listener):
    root, config = saved_listener
    attempts = []

    def construct():
        enabled = ConfigObj(str(config))["interfaces"]["Listener"].as_bool(
            "interface_enabled"
        )
        attempts.append(enabled)
        if enabled:
            raise OSError(
                errno.EADDRINUSE,
                'The interface "Listener" could not be created: Address already in use',
            )
        return "ready"

    assert (
        recovery.create_reticulum_with_recovery(
            str(root), construct=construct, max_attempts=2
        )
        == "ready"
    )
    assert attempts == [True, True, True, True, False]
    cfg = ConfigObj(str(config))
    assert cfg["interfaces"]["Other"].as_bool("interface_enabled")
    assert recovery.consume_recovery_report(str(root)) == ["Listener"]
