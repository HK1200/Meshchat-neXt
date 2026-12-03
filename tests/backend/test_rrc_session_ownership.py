# SPDX-License-Identifier: 0BSD
"""Late radio/link callbacks must not cancel a replacement RRC handshake."""

from types import SimpleNamespace

import pytest
import RNS

from meshchatnext.src.backend.rrc import manager as module
from meshchatnext.src.backend.rrc.manager import RRCHub
from tests.backend.test_rrc_server import FakeManager


@pytest.mark.parametrize("closed", ["stale", "duplicate", "absent"])
def test_old_close_cannot_stop_current_hello(closed):
    hub = RRCHub(FakeManager(), b"\x61" * 16, name="private ownership check")
    hub.auto_reconnect = False
    current, old = object(), object()
    hub.link = current
    hub.status = RRCHub.STATUS_CONNECTING
    if closed == "duplicate":
        hub._last_closed_link = old
    hub._stop_hello.clear()
    hub._on_closed(None if closed == "absent" else old)
    assert hub.link is current
    assert hub.status == RRCHub.STATUS_CONNECTING
    assert not hub._stop_hello.is_set(), (
        "An obsolete callback canceled the live handshake"
    )


def live_path(monkeypatch, identity):
    interface = SimpleNamespace(online=True, detached=False)
    monkeypatch.setattr(module, "slowest_online_bitrate", lambda: None)
    monkeypatch.setattr(RNS.Transport, "has_path", lambda _: True)
    monkeypatch.setattr(RNS.Transport, "next_hop_interface", lambda _: interface)
    monkeypatch.setattr(RNS.Transport, "interfaces", [interface])
    monkeypatch.setattr(RNS.Identity, "recall", lambda _: identity)
    return interface


def test_constructor_callback_publishes_link_before_starting_hello(monkeypatch):
    remote = RNS.Identity()
    address = RNS.Destination.hash_from_name_and_identity("rrc.hub", remote)
    hub = RRCHub(FakeManager(), address, name="private constructor check")
    hub.manager.find_local_server = lambda _: None
    hub.auto_reconnect = False
    hub._connect_epoch = 1
    live_path(monkeypatch, remote)
    observed = []
    monkeypatch.setattr(
        hub, "_on_established", lambda link: observed.append(hub.link is link)
    )
    real = RNS.Link

    class ImmediateLink:
        PENDING, ACTIVE, CLOSED = real.PENDING, real.ACTIVE, real.CLOSED

        def __init__(self, destination, established_callback, closed_callback):
            self.status = self.ACTIVE
            self.closed_callback = closed_callback
            established_callback(self)

        def set_packet_callback(self, callback):
            pass

        def teardown(self):
            self.status = self.CLOSED
            self.closed_callback(self)

    monkeypatch.setattr(RNS, "Link", ImmediateLink)
    hub._connect_worker(hub._connect_epoch)
    assert observed == [True], (
        "HELLO observed no current link during a fast establishment"
    )
    assert hub.link is not None and hub.link.status == ImmediateLink.ACTIVE


def test_obsolete_close_epoch_is_ignored_before_replacement_is_published(monkeypatch):
    remote = RNS.Identity()
    hub = RRCHub(
        FakeManager(), RNS.Destination.hash_from_name_and_identity("rrc.hub", remote)
    )
    hub.manager.find_local_server = lambda _: None
    hub.auto_reconnect = False
    hub._connect_epoch = 1
    live_path(monkeypatch, remote)
    real = RNS.Link
    links = []
    closed = []

    class HeldLink:
        PENDING, ACTIVE, CLOSED = real.PENDING, real.ACTIVE, real.CLOSED

        def __init__(self, destination, established_callback, closed_callback):
            self.status = self.ACTIVE
            self.closed_callback = closed_callback
            links.append(self)

        def set_packet_callback(self, callback):
            pass

    monkeypatch.setattr(RNS, "Link", HeldLink)
    monkeypatch.setattr(hub, "_on_closed", closed.append)
    hub._connect_worker(hub._connect_epoch)
    hub._connect_epoch += 1
    hub.link = None  # The replacement attempt has not published its link yet.
    links[0].closed_callback(links[0])
    assert not closed, "A retired connect epoch reached the new session owner"


def test_retired_interface_path_is_not_used_for_a_new_link(monkeypatch):
    remote = RNS.Identity()
    hub = RRCHub(
        FakeManager(), RNS.Destination.hash_from_name_and_identity("rrc.hub", remote)
    )
    hub.manager.find_local_server = lambda _: None
    hub.auto_reconnect = False
    hub._connect_epoch = 1
    live_path(monkeypatch, remote)
    expired, created = [], []
    monkeypatch.setattr(RNS.Transport, "interfaces", [])
    monkeypatch.setattr(RNS.Transport, "expire_path", expired.append)
    monkeypatch.setattr(RNS.Transport, "request_path", lambda _: None)
    monkeypatch.setattr(module, "path_response_window", lambda _: 0.01)

    def forbidden_link(*args, **kwargs):
        created.append(True)
        raise RuntimeError("The retired interface must never get a new link")

    monkeypatch.setattr(RNS, "Link", forbidden_link)
    hub._connect_worker(hub._connect_epoch)
    assert not created, "The link request used a path whose interface was retired"
    assert expired and all(value == hub.hub_hash for value in expired)
    assert hub.status == RRCHub.STATUS_FAILED
