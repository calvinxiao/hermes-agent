"""Snapshots must stay restorable when skills/ holds links that point out of the tree (the ``data`` extraction filter
rejects them, which used to fail the whole rollback)."""

from __future__ import annotations

import importlib
import shutil
import tarfile
from pathlib import Path

import pytest


@pytest.fixture
def backup_env(monkeypatch, tmp_path):
    home = tmp_path / ".hermes"
    (home / "skills").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    import hermes_constants
    importlib.reload(hermes_constants)
    from agent import curator_backup
    importlib.reload(curator_backup)
    return home, home / "skills", curator_backup


def _write_skill(skills: Path, name: str) -> None:
    (skills / name).mkdir(parents=True, exist_ok=True)
    (skills / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: t\n---\n\nbody\n", encoding="utf-8")


def test_rollback_works_when_the_tree_holds_an_absolute_symlink(backup_env):
    home, skills, cb = backup_env
    (home / ".skill-usage.json").write_text("{}", encoding="utf-8")
    (skills / ".usage.json").symlink_to(home / ".skill-usage.json")
    (skills / "outside-link").symlink_to(home)
    _write_skill(skills, "v1")
    cb.snapshot_skills(reason="v1")
    shutil.rmtree(skills / "v1")

    ok, msg, _ = cb.rollback()

    assert ok, msg
    assert (skills / "v1" / "SKILL.md").is_file()
    assert (skills / ".usage.json").is_symlink()


def test_rollback_skips_out_of_tree_links_in_an_older_snapshot(backup_env, tmp_path):
    _, skills, cb = backup_env
    _write_skill(skills, "v1")
    cb.snapshot_skills(reason="v1")
    archive = Path(cb.list_backups()[0]["path"]) / "skills.tar.gz"
    staging = tmp_path / "old-tree"
    _write_skill(staging, "v1")
    (staging / ".usage.json").symlink_to("/opt/data/.skill-usage.json")
    archive.unlink()
    with tarfile.open(archive, "w:gz") as tf:
        for entry in sorted(staging.iterdir()):
            tf.add(str(entry), arcname=entry.name)
    shutil.rmtree(skills / "v1")

    ok, msg, _ = cb.rollback()

    assert ok, msg
    assert (skills / "v1" / "SKILL.md").is_file()
    assert not (skills / ".usage.json").is_symlink()
