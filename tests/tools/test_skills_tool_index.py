"""skill_view's name lookup is served from an in-process index instead of walking the skills tree per call."""

import json
import os
import threading
from pathlib import Path
from unittest.mock import patch

import pytest


def _skill(root: Path, rel: str, name: str | None = None) -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    md = d / "SKILL.md"
    md.write_text(f"---\nname: {name or d.name}\ndescription: d\n---\n\n# {d.name}\n", encoding="utf-8")
    return md


@pytest.fixture
def skills_root(tmp_path):
    from tools import skills_tool_index
    skills_tool_index.invalidate()
    root = tmp_path / "skills"
    for i in range(20):
        _skill(root, f"cat{i % 4}/skill-{i}")
    with patch("tools.skills_tool.SKILLS_DIR", root):
        yield root
    skills_tool_index.invalidate()


class _CountingFrontmatter:
    """Counts frontmatter reads of SKILL.md files other than *target* (the one skill_view must read)."""

    def __init__(self, target: str):
        from tools.skills_tool_plugin import _safe_frontmatter
        self._real, self._target, self.others = _safe_frontmatter, target, 0

    def __call__(self, path=None, **kw):
        if path is not None and Path(path).parent.name != self._target:
            self.others += 1
        return self._real(path, **kw)


def test_repeated_view_reads_no_other_skill(skills_root):
    """A lookup must not cost a read of every SKILL.md: on a network mount that is seconds per call."""
    from tools.skills_tool import skill_view

    assert json.loads(skill_view("skill-7"))["success"]
    counter = _CountingFrontmatter("skill-7")
    with patch("tools.skills_tool._safe_frontmatter", counter):
        result = json.loads(skill_view("skill-7"))

    assert result["success"], result
    assert counter.others == 0


def test_skill_created_after_the_first_lookup_is_found_at_once(skills_root):
    from tools.skills_tool import skill_view

    assert json.loads(skill_view("skill-1"))["success"]
    _skill(skills_root, "cat2/brand-new")

    assert json.loads(skill_view("brand-new"))["success"]


def test_frontmatter_rename_in_place_is_seen(skills_root):
    from tools.skills_tool import skill_view

    md = skills_root / "cat1" / "skill-1" / "SKILL.md"
    assert json.loads(skill_view("skill-1"))["success"]
    md.write_text("---\nname: renamed\ndescription: d\n---\n\n# x\n", encoding="utf-8")
    os.utime(md, ns=(md.stat().st_atime_ns, md.stat().st_mtime_ns + 1_000_000))

    assert json.loads(skill_view("renamed"))["success"]


def test_skill_nested_inside_another_skill_is_found_after_the_index_was_built(skills_root):
    """A nested skill only moves its parent skill dir's mtime, which the signature does not watch."""
    from tools.skills_tool import skill_view

    assert json.loads(skill_view("skill-3"))["success"]
    _skill(skills_root, "cat3/skill-3/nested-child")

    assert json.loads(skill_view("nested-child"))["success"]


def test_deleted_skill_is_not_served(skills_root):
    import shutil
    from tools.skills_tool import skill_view

    assert json.loads(skill_view("skill-2"))["success"]
    shutil.rmtree(skills_root / "cat2" / "skill-2")

    assert not json.loads(skill_view("skill-2"))["success"]


def test_root_bookkeeping_writes_do_not_rebuild(skills_root, monkeypatch):
    """Writes like .curator_state touch the root's mtime; once the TTL lapses they must not cost a rebuild."""
    from tools import skills_tool_index

    reads = []
    def read_name(p):
        reads.append(p)
    skills_tool_index.lookup(skills_root, "skill-3", read_name)
    (skills_root / ".curator_state").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(skills_tool_index, "TTL_SECONDS", 0)
    reads.clear()

    skills_tool_index.lookup(skills_root, "skill-3", read_name)

    assert reads == []


def test_skill_written_during_a_walk_is_not_hidden_by_that_walk(skills_root):
    """skill_manage invalidates after writing; a walk already in flight must not store its older index."""
    from tools import skills_tool_index

    def read_name(p):  # runs after the walk listed the tree
        if not (skills_root / "cat3" / "skill-5").exists():
            _skill(skills_root, "cat3/skill-5")
            skills_tool_index.invalidate()

    skills_tool_index.lookup(skills_root, "skill-5", read_name)

    assert len(skills_tool_index.lookup(skills_root, "skill-5", read_name)[0]) == 2


def test_concurrent_misses_share_one_walk(skills_root, monkeypatch):
    from tests.waiting import wait_until
    from tools import skills_tool_index

    skills_tool_index.lookup(skills_root, "skill-4", lambda p: None)
    reads, entered = [], []
    lock = threading.Lock()
    def read_name(p):
        with lock:
            reads.append(p)
    real_current = skills_tool_index._current
    def counting_current(root, read):
        entered.append(1)
        return real_current(root, read)
    monkeypatch.setattr(skills_tool_index, "_current", counting_current)
    threads = [threading.Thread(target=skills_tool_index.lookup, args=(skills_root, "no-such-skill", read_name))
               for _ in range(8)]
    with skills_tool_index._root_lock(str(skills_root)):  # every miss is in flight before any walk starts
        for t in threads:
            t.start()
        wait_until(lambda: len(entered) == 8, what="all lookups queued on the root lock")
    for t in threads:
        t.join()

    assert len(reads) == 20


def test_concurrent_first_lookups_build_once(skills_root):
    from tools.skills_tool_index import lookup

    reads = []
    lock = threading.Lock()
    def read_name(p):
        with lock:
            reads.append(p)
    threads = [threading.Thread(target=lookup, args=(skills_root, "skill-4", read_name)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(reads) == 20


def test_legacy_flat_markdown_inside_excluded_dirs_is_not_a_skill(skills_root):
    from tools.skills_tool_index import lookup

    (skills_root / ".archive").mkdir()
    (skills_root / ".archive" / "old-flat.md").write_text("# old\n", encoding="utf-8")
    (skills_root / "cat0" / "live-flat.md").write_text("# live\n", encoding="utf-8")

    assert lookup(skills_root, "old-flat", lambda p: None) == ([], [])
    assert lookup(skills_root, "live-flat", lambda p: None)[1] == [skills_root / "cat0" / "live-flat.md"]


@pytest.fixture
def two_roots(skills_root, tmp_path):
    """The local root plus one external_dirs root, each holding skills the other lacks."""
    ext = tmp_path / "vendor"
    for i in range(10):
        _skill(ext, f"growth/ext-{i}")
    with patch("agent.skill_utils.get_external_skills_dirs", return_value=[ext]):
        yield skills_root, ext


@pytest.mark.parametrize("name", ["ext-3", "skill-3", "cat3/skill-3"])
def test_repeated_view_with_external_dirs_reads_no_other_skill(two_roots, name):
    """Every root but one lacks the name; that is not a reason to walk them all again on each call."""
    from tools.skills_tool import skill_view

    assert json.loads(skill_view(name))["success"]
    counter = _CountingFrontmatter(name.rsplit("/", 1)[-1])
    with patch("tools.skills_tool._safe_frontmatter", counter):
        result = json.loads(skill_view(name))

    assert result["success"], result
    assert counter.others == 0


def test_skill_created_in_another_root_after_the_first_lookup_is_found_at_once(two_roots):
    from tools.skills_tool import skill_view

    _local, ext = two_roots
    assert json.loads(skill_view("skill-1"))["success"]
    assert json.loads(skill_view("ext-1"))["success"]
    _skill(ext, "growth/brand-new")

    assert json.loads(skill_view("brand-new"))["success"]
