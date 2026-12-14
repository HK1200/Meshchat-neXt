"""Reticulum announces segment sizes before revealing encrypted file metadata."""

import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
import RNS
from rns_filesync.constants import HASH_DB_NAME
from rns_filesync.permissions import PermissionStore
from rns_filesync.service import FileSyncService

pytestmark = pytest.mark.unit
BODY = b"approved file"
FIRST, LAST = b"1" * 32, b"2" * 32
SENDER = b"A" * 16


def advert(link, index=1, size=220, original=FIRST):
    return SimpleNamespace(
        link=link,
        get_data_size=lambda: size,
        get_transfer_size=lambda: 110,
        has_metadata=lambda: True,
        i=index,
        l=2,
        o=original,
        get_hash=lambda: FIRST if index == 1 else LAST,
    )


@pytest.fixture
def pair(tmp_path):
    peer = SimpleNamespace(hash=SENDER)
    link = SimpleNamespace(get_remote_identity=lambda: peer)
    service = FileSyncService(
        identity=SimpleNamespace(hash=b"B" * 16),
        sync_directory=str(tmp_path),
        permissions=PermissionStore({SENDER.hex(): ["write"]}, enforce=True),
    )
    service._send = lambda *_: None
    return service, link


def resource(link):
    return SimpleNamespace(
        link=link,
        status=RNS.Resource.COMPLETE,
        total_size=220,
        original_hash=FIRST,
        hash=LAST,
        segment_index=2,
        total_segments=2,
        data=io.BytesIO(BODY),
        metadata={
            "filepath": b"test.bin",
            "size": len(BODY),
            "hash": hashlib.sha256(BODY).hexdigest().encode(),
        },
    )


def request(service, link):
    service._request_file(
        link, "test.bin", {"size": len(BODY), "hash": hashlib.sha256(BODY).hexdigest()}
    )


def test_order_and_commit(pair, tmp_path):
    service, link = pair
    assert not service._on_resource_advert(advert(link))
    request(service, link)
    assert not service._on_resource_advert(advert(link, 2))
    assert not service._on_resource_advert(
        advert(link, size=service.max_incoming_file_bytes + 1)
    )
    assert service._on_resource_advert(advert(link))
    assert not service._on_resource_advert(advert(link))
    assert not service._on_resource_advert(advert(link, 2, original=LAST))
    assert not service._on_resource_advert(advert(link, 2, size=221))
    assert service._on_resource_advert(advert(link, 2))
    assert not service._on_resource_advert(advert(link, 2))
    assert not (tmp_path / "test.bin").exists()
    service._on_resource_concluded(resource(link))
    assert (tmp_path / "test.bin").read_bytes() == BODY
    assert not service._inbound_resources and not service._requests


@pytest.mark.parametrize(
    "reason",
    [
        "wrong_path",
        "wrong_file",
        "wrong_size",
        "wrong_segment",
        "revoked",
        "different_request",
        "missing_metadata",
    ],
)
def test_failed_completion_keeps_existing_file(pair, tmp_path, reason):
    service, link = pair
    request(service, link)
    assert service._on_resource_advert(advert(link))
    assert service._on_resource_advert(advert(link, 2))
    dest = tmp_path / "test.bin"
    dest.write_bytes(b"unchanged")
    item = resource(link)
    if reason == "wrong_path":
        item.metadata["filepath"] = b"other.bin"
    if reason == "wrong_file":
        changed = b"X" * len(BODY)
        item.metadata["hash"] = hashlib.sha256(changed).hexdigest()
        item.data = io.BytesIO(changed)
    if reason == "wrong_size":
        item.metadata["size"] = len(BODY) + 1
    if reason == "wrong_segment":
        item.hash = FIRST
    if reason == "revoked":
        service.permissions = PermissionStore(enforce=True)
    if reason == "different_request":
        service._requests.pop("test.bin")
    if reason == "missing_metadata":
        item.metadata = None
    service._on_resource_concluded(item)
    assert dest.read_bytes() == b"unchanged"
    assert not (tmp_path / "other.bin").exists()
    assert not service._inbound_resources


def test_pending_request_bound_to_approved_link(pair):
    service, link = pair
    request(service, link)
    other = SimpleNamespace(get_remote_identity=link.get_remote_identity)
    assert not service._on_resource_advert(advert(other))
    service.permissions = PermissionStore(enforce=True)
    assert not service._on_resource_advert(advert(link))
    service._on_link_closed(link)
    assert not service._requests


def test_concurrent_inventory_save(pair, tmp_path):
    service, _ = pair
    service.inventory.set_file("test.bin", {"size": len(BODY)})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: service.inventory.save(), range(40)))
    assert (
        json.loads((tmp_path / HASH_DB_NAME).read_text())
        == service.inventory.snapshot()
    )


def test_transfer_budget_and_replay(pair):
    service, link = pair
    request(service, link)
    a = advert(link)
    a.get_transfer_size = lambda: 400
    assert service._on_resource_advert(a)
    assert not service._on_resource_advert(advert(link, 2))
    service._on_link_closed(link)
    assert not service._inbound_resources and not service._requests


def test_empty_requires_matching_request(pair, tmp_path):
    service, link = pair
    path = tmp_path / "test.bin"
    path.write_bytes(BODY)
    digest = hashlib.sha256(b"").hexdigest()
    reply = {"path": path.name, "hash": digest}
    service._handle_empty_file(reply, link)
    assert path.read_bytes() == BODY
    service._request_file(link, path.name, {"size": 0, "hash": digest})
    service._handle_empty_file(dict(reply, hash="a" * 64), link)
    service._handle_empty_file(
        reply, SimpleNamespace(get_remote_identity=link.get_remote_identity)
    )
    assert path.read_bytes() == BODY
    service._handle_empty_file(reply, link)
    assert path.read_bytes() == b""
    assert not service._requests and not service._incoming
