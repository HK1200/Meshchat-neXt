# SPDX-License-Identifier: 0BSD

import pytest

from meshchatnext.src.backend import reticulum_config_guard as guard


def test_reticulum_config_has_required_sections(tmp_path):
    config_path = tmp_path / "config"
    config_path.write_text("[reticulum]\n", encoding="utf-8")
    assert guard.reticulum_config_has_required_sections(str(config_path)) is False

    config_path.write_text("[reticulum]\n[interfaces]\n", encoding="utf-8")
    assert guard.reticulum_config_has_required_sections(str(config_path)) is True


def test_reticulum_config_is_parseable_rejects_broken_configobj(tmp_path):
    config_path = tmp_path / "config"
    config_path.write_text(
        "[reticulum]\n[[broken\n[interfaces]\n",
        encoding="utf-8",
    )
    assert guard.reticulum_config_has_required_sections(str(config_path)) is True
    assert guard.reticulum_config_is_parseable(str(config_path)) is False


def test_backup_reticulum_config_file_creates_copy(tmp_path):
    config_path = tmp_path / "config"
    config_path.write_text("broken", encoding="utf-8")

    backup_path = guard.backup_reticulum_config_file(str(config_path))
    assert backup_path is not None
    assert ".corrupt." in backup_path
    assert open(backup_path, encoding="utf-8").read() == "broken"


def test_repair_unparseable_reticulum_config_rewrites_file(tmp_path):
    config_path = tmp_path / "config"
    config_path.write_text(
        "[reticulum]\n[[broken\n[interfaces]\n",
        encoding="utf-8",
    )
    assert guard.repair_unparseable_reticulum_config(str(config_path))
    assert guard.reticulum_config_is_parseable(str(config_path))
    assert "AutoInterface" not in config_path.read_text(encoding="utf-8")


def test_repair_unparseable_reticulum_config_skips_valid_file(tmp_path):
    config_path = tmp_path / "config"
    config_path.write_text(
        """[reticulum]
share_instance = False

[interfaces]
""",
        encoding="utf-8",
    )

    original = config_path.read_bytes()
    assert not guard.repair_unparseable_reticulum_config(str(config_path))
    assert config_path.read_bytes() == original
    assert not list(tmp_path.glob("config.corrupt.*"))


def test_backups_in_same_second_preserve_each_original(tmp_path, monkeypatch):
    monkeypatch.setattr(guard.time, "strftime", lambda *_args: "20261212-190000")
    path = tmp_path / "config"
    path.write_bytes(b"earlier")
    first = guard.backup_reticulum_config_file(str(path))
    path.write_bytes(b"later")
    second = guard.backup_reticulum_config_file(str(path))
    assert first and second and first != second
    assert (tmp_path / first).read_bytes() == b"earlier"
    assert (tmp_path / second).read_bytes() == b"later"


def test_repair_preserves_concurrent_edit(tmp_path, monkeypatch):
    path = tmp_path / "config"
    path.write_bytes(b"[[broken")
    backup = guard.backup_reticulum_config_file

    def edit_after_backup(config_path):
        saved = backup(config_path)
        path.write_bytes(b"[reticulum]\n[interfaces]\n")
        return saved

    monkeypatch.setattr(guard, "backup_reticulum_config_file", edit_after_backup)
    with pytest.raises(OSError, match="changed during backup"):
        guard.repair_unparseable_reticulum_config(str(path))
    assert path.read_bytes() == b"[reticulum]\n[interfaces]\n"
    assert next(tmp_path.glob("config.corrupt.*")).read_bytes() == b"[[broken"


def test_backup_io_failure_keeps_only_the_original(tmp_path, monkeypatch):
    path = tmp_path / "config"
    path.write_bytes(b"[[broken")

    def fail_copy(source, destination):
        destination.write(source.read(2))
        raise OSError("simulated disk full")

    monkeypatch.setattr(guard.shutil, "copyfileobj", fail_copy)
    with pytest.raises(OSError, match="backup"):
        guard.repair_unparseable_reticulum_config(str(path))
    assert path.read_bytes() == b"[[broken"
    assert list(tmp_path.iterdir()) == [path]
