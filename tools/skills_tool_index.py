"""Name -> SKILL.md index per skills root, so ``skill_view`` does not walk the whole tree on every lookup.

One walk that reads every SKILL.md's frontmatter costs seconds on a network-mounted skills dir (~230 skills,
3 s measured), and skill_view used to do it — plus an unpruned ``rglob`` — on every call. A hit is served
from the index; a miss, or a hit whose SKILL.md changed, walks again. When the TTL lapses a cheap
signature (top-level names + every category directory's mtime) decides whether to rebuild, which bounds
how long another process's new same-name skill can go unnoticed behind an existing hit.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from agent.skill_utils import EXCLUDED_SKILL_DIRS, SKILL_SUPPORT_DIRS, is_skill_support_path

TTL_SECONDS = 30.0
_MAX_ROOTS = 16  # profiles x project roots served by one process


@dataclass(frozen=True)
class _Entry:
    skill_md: Path
    stat_key: tuple[int, int]


@dataclass
class _RootIndex:
    by_alias: dict[str, list[_Entry]]  # directory basename and frontmatter ``name`` -> SKILL.md files
    flat_md: dict[str, list[Path]]  # legacy ``<name>.md`` not owned by a directory skill
    category_dirs: tuple[str, ...]
    signature: tuple
    built_at: float  # when the walk started: the index reflects the tree at least as of then
    checked_at: float


_indexes: OrderedDict[str, _RootIndex] = OrderedDict()
_root_locks: dict[str, threading.Lock] = {}
_lock = threading.Lock()
_generation = 0  # bumped by invalidate(); a walk that started before the bump must not store its index


def invalidate() -> None:
    """Drop every index (explicit reloads and in-process skill writes must not wait for a signature change)."""
    global _generation
    with _lock:
        _indexes.clear()
        _generation += 1


def _stat_key(path: Path) -> Optional[tuple[int, int]]:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _signature(root: Path, category_dirs) -> tuple:
    try:
        names = tuple(sorted(e.name for e in os.scandir(root) if not e.name.startswith(".")))
    except OSError:
        names = ()
    return names, tuple(_stat_key(Path(d)) for d in category_dirs)


def _build(root: Path, read_name: Callable[[Path], object]) -> _RootIndex:
    started = time.monotonic()
    by_alias: dict[str, list[_Entry]] = {}
    flat_md: dict[str, list[Path]] = {}
    category_dirs: list[str] = []
    owned: set[str] = set()  # directories inside a directory skill: their markdown is package content
    skill_mds: list[Path] = []
    top = str(root)
    for dirpath, dirs, files in os.walk(top, followlinks=True):
        has_skill_md = "SKILL.md" in files
        dirs[:] = [d for d in dirs if d not in EXCLUDED_SKILL_DIRS and not (has_skill_md and d in SKILL_SUPPORT_DIRS)]
        if dirpath != top:  # the root's own changes are covered by the top-level names in the signature
            if has_skill_md or os.path.dirname(dirpath) in owned:
                owned.add(dirpath)
            else:
                category_dirs.append(dirpath)
        if has_skill_md:
            skill_mds.append(Path(dirpath) / "SKILL.md")
        if dirpath in owned:
            continue
        for f in files:
            if f.endswith(".md") and f != "SKILL.md":
                md = Path(dirpath) / f
                if not is_skill_support_path(md):
                    flat_md.setdefault(f[:-3], []).append(md)
    for skill_md in sorted(skill_mds):
        entry = _Entry(skill_md, _stat_key(skill_md) or (0, 0))
        aliases = {skill_md.parent.name}
        name = read_name(skill_md)
        if isinstance(name, str) and name:
            aliases.add(name)
        for alias in aliases:
            by_alias.setdefault(alias, []).append(entry)
    for paths in flat_md.values():
        paths.sort()
    dirs_tuple = tuple(category_dirs)
    return _RootIndex(by_alias, flat_md, dirs_tuple, _signature(root, dirs_tuple), started, time.monotonic())


def _root_lock(key: str) -> threading.Lock:
    with _lock:
        return _root_locks.setdefault(key, threading.Lock())


def _build_and_store(key: str, root: Path, read_name: Callable[[Path], object]) -> _RootIndex:
    with _lock:
        generation = _generation
    idx = _build(root, read_name)
    with _lock:
        # Invalidated mid-walk: the walk may predate that write, so serve it to this caller only.
        if generation == _generation:
            _indexes[key] = idx
            _indexes.move_to_end(key)
            while len(_indexes) > _MAX_ROOTS:
                _indexes.popitem(last=False)
    return idx


def _current(root: Path, read_name: Callable[[Path], object]) -> _RootIndex:
    key = str(root)
    with _root_lock(key):  # single-flight: concurrent callers wait for one build instead of each walking
        with _lock:
            idx = _indexes.get(key)
        if idx is not None:
            if time.monotonic() - idx.checked_at < TTL_SECONDS:
                return idx
            if _signature(root, idx.category_dirs) == idx.signature:
                idx.checked_at = time.monotonic()
                return idx
        return _build_and_store(key, root, read_name)


def _rebuild(root: Path, read_name: Callable[[Path], object], since: float) -> _RootIndex:
    """Walk again, unless another caller's walk started after *since* (this lookup's start)."""
    key = str(root)
    with _root_lock(key):
        with _lock:
            current = _indexes.get(key)
        if current is not None and current.built_at >= since:
            return current
        return _build_and_store(key, root, read_name)


def _hits(idx: _RootIndex, name: str) -> tuple[list[_Entry], list[Path]]:
    return idx.by_alias.get(name, []), idx.flat_md.get(name, [])


def lookup(root: Path, name: str, read_name: Callable[[Path], object],
           *, rebuild_on_miss: bool = True) -> tuple[list[Path], list[Path]]:
    """``(SKILL.md files matching *name* by directory or frontmatter name, legacy flat .md files named *name*)``.

    ``rebuild_on_miss=False`` serves a miss from the index; a stale hit still walks again."""
    started = time.monotonic()
    idx = _current(root, read_name)
    entries, flat = _hits(idx, name)
    stale_hit = any(_stat_key(e.skill_md) != e.stat_key for e in entries) or any(not p.exists() for p in flat)
    miss = rebuild_on_miss and not (entries or flat)
    if (stale_hit or miss) and idx.built_at < started:
        # A miss walks the tree again, as skill_view did on every call before the index, so what the
        # signature cannot see (a skill nested inside another, an in-place frontmatter rename) still loads.
        # Callers that queued behind the same walk reuse it instead of walking once each.
        idx = _rebuild(root, read_name, since=started)
        entries, flat = _hits(idx, name)
    return [e.skill_md for e in entries], list(flat)
