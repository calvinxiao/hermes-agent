"""Where tools/skill_usage.py keeps its sidecar."""

import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def usage_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    (home / "skills").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    import tools.skill_usage as mod
    importlib.reload(mod)
    return home, mod


def _record(path: Path, name: str) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))[name]


def test_bumps_never_write_into_the_skills_dir(usage_home):
    """skills/ may be a network mount shared with the sandbox; the sidecar and its lock live beside it."""
    home, mod = usage_home
    mod.bump_view("alpha")
    mod.bump_use("alpha")

    assert sorted(p.name for p in (home / "skills").iterdir()) == []
    assert _record(home / ".skill-usage.json", "alpha")["view_count"] == 1


def test_symlinked_legacy_path_is_left_alone(usage_home):
    """The pre-move workaround linked skills/.usage.json to the new location; the move must not disturb it."""
    home, mod = usage_home
    target = home / ".skill-usage.json"
    target.write_text(json.dumps({"alpha": {"view_count": 5}}), encoding="utf-8")
    legacy = home / "skills" / ".usage.json"
    legacy.symlink_to(target)

    mod.bump_view("alpha")

    assert legacy.is_symlink()
    assert _record(target, "alpha")["view_count"] == 6


def test_view_and_use_lands_both_counters_and_emits_once(usage_home, monkeypatch):
    home, mod = usage_home
    emitted = []
    monkeypatch.setattr(mod, "_emit_skill_lifecycle", lambda name, action, **kw: emitted.append((name, action)))

    mod.bump_view_and_use("alpha", task_id="t", session_id="s")

    rec = _record(home / ".skill-usage.json", "alpha")
    assert (rec["view_count"], rec["use_count"]) == (1, 1)
    assert emitted == [("alpha", "loaded")]
