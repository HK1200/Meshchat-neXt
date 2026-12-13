# SPDX-License-Identifier: 0BSD
"""The GUI proof must choose the packaged desktop shell, never another executable."""

import importlib.util
import plistlib
import socket
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts/ci/verify-desktop-candidate-gui.py"
)
spec = importlib.util.spec_from_file_location("desktop_gui", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_windows_shell_is_distinct_from_frozen_backend(tmp_path):
    root = tmp_path / "unpacked"
    backend = root / "resources/backend/MeshchatNext.exe"
    backend.parent.mkdir(parents=True)
    backend.touch()
    (root / "resources/app.asar").touch()
    desktop = root / "Meshchat neXt.exe"
    desktop.touch()
    (root / "crashpad_handler.exe").touch()
    assert module.desktop_executable(backend) == desktop


def test_ambiguous_windows_shell_is_not_executed(tmp_path):
    backend = tmp_path / "resources/backend/MeshchatNext.exe"
    backend.parent.mkdir(parents=True)
    (tmp_path / "resources/app.asar").touch()
    (tmp_path / "first.exe").touch()
    (tmp_path / "second.exe").touch()
    with pytest.raises(ValueError, match="Ambiguous"):
        module.desktop_executable(backend)


@pytest.mark.parametrize("name", ["../outside", "/usr/bin/other", ".."])
def test_mac_bundle_cannot_select_an_outside_executable(tmp_path, name):
    app = tmp_path / "Meshchat neXt.app"
    backend = app / "Contents/Resources/backend/MeshchatNext"
    backend.parent.mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": name})
    )
    with pytest.raises(ValueError, match="Unsafe"):
        module.desktop_executable(backend)


def test_mac_shell_is_read_from_original_bundle_info(tmp_path):
    app = tmp_path / "Meshchat neXt.app"
    backend = app / "Contents/Resources/backend/MeshchatNext"
    backend.parent.mkdir(parents=True)
    (app / "Contents/Resources/app.asar").touch()
    desktop = app / "Contents/MacOS/Meshchat neXt"
    desktop.parent.mkdir(parents=True)
    desktop.touch()
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": desktop.name})
    )
    assert module.desktop_executable(backend) == desktop


def test_backend_without_a_desktop_bundle_is_not_a_gui_pass(tmp_path):
    with pytest.raises(ValueError, match="no desktop shell"):
        module.desktop_executable(tmp_path / "MeshchatNext")


def test_desktop_port_refuses_a_competing_app_without_stopping_it():
    with socket.socket() as occupied:
        try:
            occupied.bind(("127.0.0.1", 9338))
        except OSError:
            pytest.skip("The real desktop is using its normal port")
        occupied.listen()
        with pytest.raises(OSError):
            module.desktop_port()
        assert occupied.getsockname() == ("127.0.0.1", 9338)


def test_desktop_port_accepts_a_closed_owned_listener():
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", 9338))
        except OSError:
            pytest.skip("The real desktop is using its normal port")
        listener.listen()
        with socket.create_connection(("127.0.0.1", 9338), timeout=1) as client:
            accepted, _ = listener.accept()
            accepted.close()
            assert client.recv(1) == b""
    assert module.desktop_port() == 9338


def test_preload_hash_matches_checkout_newlines_without_changing_files(tmp_path):
    generated = tmp_path / "generated.js"
    checkout = tmp_path / "checkout.js"
    original = b"// original preload\nreturn process.versions.electron;\n"
    converted = original.replace(b"\n", b"\r\n")
    generated.write_bytes(original)
    checkout.write_bytes(converted)
    assert module.preload_source_digest(generated) == module.preload_source_digest(
        checkout
    )
    assert generated.read_bytes() == original
    assert checkout.read_bytes() == converted
    checkout.write_bytes(converted.replace(b"versions.electron", b"versions.node"))
    assert module.preload_source_digest(generated) != module.preload_source_digest(
        checkout
    )


def test_desktop_certificate_before_and_after_identity_start(tmp_path):
    root = tmp_path / "storage/ssl/cert.pem"
    identity = tmp_path / "storage/identities/fixture/ssl/cert.pem"
    assert module.profile_certificate(tmp_path) is None
    root.parent.mkdir(parents=True)
    root.touch()
    assert module.profile_certificate(tmp_path) == root
    identity.parent.mkdir(parents=True)
    identity.touch()
    with pytest.raises(ValueError, match="Ambiguous"):
        module.profile_certificate(tmp_path)
    root.unlink()
    assert module.profile_certificate(tmp_path) == identity


def test_desktop_certificate_cannot_follow_an_external_link(tmp_path):
    profile = tmp_path / "profile"
    cert = profile / "storage/ssl/cert.pem"
    cert.parent.mkdir(parents=True)
    outside = tmp_path / "external.pem"
    outside.touch()
    try:
        cert.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symbolic links is unavailable")
    with pytest.raises(ValueError, match="outside"):
        module.profile_certificate(profile)
