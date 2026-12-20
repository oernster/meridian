"""An interpreter whose packages have lost installed files is refused.

Upgrading PySide6 6.11 to 6.12.1 in place left every version satisfied while
pip's removal of the old Addons wheel deleted files the new wheels had just
written, PySide6/__init__.py among them. The suite still passed and the build
froze a setup program that died importing QtWidgets. `build_requirements`
now reads every installed package's own RECORD; these tests hold that check
and hold the interpreter running the suite to it.

The fake installs below are real .dist-info directories on a real sys.path
entry, found by the real `importlib.metadata`; nothing is mocked.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from packaging.requirements import Requirement

_ROOT = Path(__file__).parent.parent.parent
_PACKAGE = "meridian-fake-package"
_DEPENDENCY = "meridian-fake-dependency"
_OPTIONAL = "meridian-fake-optional"
_KEPT = "kept.py"
_LOST = "lost.dll"


def _load_build_requirements() -> ModuleType:
    """Load the root build module without putting the root on `sys.path`."""
    spec = importlib.util.spec_from_file_location(
        "build_requirements", _ROOT / "build_requirements.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_BUILD_REQUIREMENTS = _load_build_requirements()


def _install(
    site: Path, name: str, files: dict[str, bool], requires: tuple[str, ...] = ()
) -> None:
    """Write a .dist-info for `name` recording `files`; True means present."""
    folder = name.replace("-", "_")
    info = site / f"{folder}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\n"
        f"Name: {name}\n"
        "Version: 1.0\n" + "".join(f"Requires-Dist: {r}\n" for r in requires),
        encoding="utf-8",
    )
    package = site / folder
    package.mkdir(exist_ok=True)
    rows = []
    for file, present in files.items():
        rows.append(f"{folder}/{file},,\n")
        if present:
            (package / file).write_text("", encoding="utf-8")
    rows.append(f"{info.name}/METADATA,,\n")
    (info / "RECORD").write_text("".join(rows), encoding="utf-8")


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.syspath_prepend(str(tmp_path))
    return tmp_path


def test_the_interpreter_running_the_suite_is_intact() -> None:
    requirements = _BUILD_REQUIREMENTS.read_requirements(
        _ROOT / _BUILD_REQUIREMENTS.REQUIREMENTS_FILE
    )
    damage = _BUILD_REQUIREMENTS.find_damage(requirements)
    assert not damage.lines, (
        "This interpreter's packages have lost installed files:\n"
        + "\n".join(damage.lines)
        + "\nRepair it as DEVELOPMENT.md, Upgrading PySide6, says."
    )


def test_an_intact_install_reports_nothing(site: Path) -> None:
    _install(site, _PACKAGE, {_KEPT: True})
    damage = _BUILD_REQUIREMENTS.find_damage([Requirement(_PACKAGE)])
    assert damage.lines == () and damage.remove == ()


def test_a_lost_file_is_named(site: Path) -> None:
    _install(site, _PACKAGE, {_KEPT: True, _LOST: False})
    damage = _BUILD_REQUIREMENTS.find_damage([Requirement(_PACKAGE)])
    assert len(damage.lines) == 1
    assert _PACKAGE in damage.lines[0] and _LOST in damage.lines[0]


def test_lost_bytecode_is_not_damage(site: Path) -> None:
    _install(site, _PACKAGE, {_KEPT: True, "cached.pyc": False})
    assert _BUILD_REQUIREMENTS.find_damage([Requirement(_PACKAGE)]).lines == ()


def test_damage_in_a_dependency_removes_the_whole_family(site: Path) -> None:
    _install(site, _PACKAGE, {_KEPT: True}, requires=(_DEPENDENCY,))
    _install(site, _DEPENDENCY, {_LOST: False})
    damage = _BUILD_REQUIREMENTS.find_damage([Requirement(_PACKAGE)])
    assert len(damage.lines) == 1 and _DEPENDENCY in damage.lines[0]
    assert set(damage.remove) == {_PACKAGE, _DEPENDENCY}


def test_an_extra_and_an_absent_dependency_are_not_followed(site: Path) -> None:
    _install(
        site,
        _PACKAGE,
        {_KEPT: True},
        requires=(f'{_OPTIONAL}; extra == "full"', "meridian-not-installed"),
    )
    _install(site, _OPTIONAL, {_LOST: False})
    family = _BUILD_REQUIREMENTS.installed_closure(_PACKAGE)
    assert [d.metadata["Name"] for d in family] == [_PACKAGE]


def test_check_requirements_stops_a_damaged_build(site: Path) -> None:
    _install(site, _PACKAGE, {_LOST: False})
    (site / _BUILD_REQUIREMENTS.BUILD_REQUIREMENTS_FILE).write_text(
        f"{_PACKAGE}\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit) as stopped:
        _BUILD_REQUIREMENTS.check_requirements(site)
    message = str(stopped.value)
    assert _LOST in message
    assert f"pip uninstall -y {_PACKAGE}" in message
