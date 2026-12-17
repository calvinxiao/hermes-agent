"""Bundled backend plugins ride every dependency generation, selection or not."""
from __future__ import annotations

from pathlib import Path

from pm.plugin_declarations import bundled_backend_requirements


def _plugin(root: Path, name: str, *, kind: str | None, dependencies: list[str] | None) -> None:
    directory = root / "plugins" / name
    directory.mkdir(parents=True)
    manifest = f"name: {name}\n" if kind is None else f"name: {name}\nkind: {kind}\n"
    (directory / "plugin.yaml").write_text(manifest, encoding="utf-8")
    if dependencies is not None:
        specs = ", ".join(f'"{spec}"' for spec in dependencies)
        (directory / "pyproject.toml").write_text(
            f'[project]\nname="{name}"\nversion="1"\ndependencies=[{specs}]\n', encoding="utf-8")


def test_backend_requirements_are_collected_and_deduplicated(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _plugin(root, "sandbox", kind="backend", dependencies=["sandbox-sdk==0.4.6"])
    _plugin(root, "twin", kind="backend", dependencies=["sandbox-sdk==0.4.6"])
    _plugin(root, "extra", kind="standalone", dependencies=["unwanted==1"])

    assert bundled_backend_requirements(root) == ("sandbox-sdk==0.4.6",)


def test_plugins_without_a_backend_kind_or_declaration_are_skipped(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _plugin(root, "legacy", kind=None, dependencies=["legacy==1"])
    _plugin(root, "bare", kind="backend", dependencies=None)
    (root / "plugins" / "loose").mkdir()

    assert bundled_backend_requirements(root) == ()


def test_a_missing_plugins_tree_needs_nothing(tmp_path: Path) -> None:
    assert bundled_backend_requirements(tmp_path / "hermes") == ()
