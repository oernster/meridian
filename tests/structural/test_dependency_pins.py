"""requirements.txt is the one statement of what Meridian needs.

The bundle prune rules in `build_resources.py` are measured against one
PySide6 wheel. A new wheel can add Qt files they have never seen (6.12.1 added
`qml/QtGraphs2D`), which stops a build mid-way at the link audit. So PySide6 is
pinned, once, in requirements.txt; `pyproject.toml` reads its dependencies from
that file, `build_flatpak.sh` installs from it and the three PyInstaller scripts
refuse an interpreter that does not satisfy it. These tests hold all of that.
"""

from __future__ import annotations

import importlib.util
import re
import tomllib
from pathlib import Path
from types import ModuleType

import pytest
from packaging.requirements import Requirement

_ROOT = Path(__file__).parent.parent.parent
_PYINSTALLER_SCRIPTS = ("buildexe.py", "buildinstaller.py", "builddmg.py")
_FLATPAK_SCRIPT = "build_flatpak.sh"
# A PySide6 requirement carrying a version number, however it is spelt. The
# digit is what tells a version from the Flatpak's own `^PySide6==` pattern.
_VERSIONED_PYSIDE = re.compile(r"PySide6\s*(?:==|>=|<=|~=|!=|>|<)\s*\d", re.IGNORECASE)
# A package every test run has installed, for exercising the check.
_INSTALLED_PACKAGE = "pytest"
_ABSENT_PACKAGE = "meridian-no-such-package"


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


def _requirements() -> list[Requirement]:
    return _BUILD_REQUIREMENTS.read_requirements(
        _ROOT / _BUILD_REQUIREMENTS.REQUIREMENTS_FILE
    )


def test_pyside6_is_pinned_to_one_release() -> None:
    pyside = [r for r in _requirements() if r.name.lower() == "pyside6"]
    assert len(pyside) == 1, "requirements.txt must name PySide6 exactly once"
    specifiers = list(pyside[0].specifier)
    assert [s.operator for s in specifiers] == [
        "=="
    ], f"PySide6 must be pinned with a single ==, not '{pyside[0].specifier}'"


def test_pyproject_reads_its_dependencies_from_requirements() -> None:
    pyproject = tomllib.loads((_ROOT / "pyproject.toml").read_text("utf-8"))
    project = pyproject["project"]
    assert "dependencies" not in project, "pyproject.toml states dependencies twice"
    assert "dependencies" in project["dynamic"]
    dynamic = pyproject["tool"]["setuptools"]["dynamic"]["dependencies"]
    assert dynamic == {"file": [_BUILD_REQUIREMENTS.REQUIREMENTS_FILE]}


def test_no_build_script_states_a_pyside6_version() -> None:
    offenders = [
        name
        for name in (*_PYINSTALLER_SCRIPTS, _FLATPAK_SCRIPT)
        if _VERSIONED_PYSIDE.search((_ROOT / name).read_text(encoding="utf-8"))
    ]
    assert not offenders, "Scripts stating their own PySide6 version:\n" + (
        "\n".join(offenders)
    )


def test_the_flatpak_installs_from_requirements() -> None:
    script = (_ROOT / _FLATPAK_SCRIPT).read_text(encoding="utf-8")
    assert "grep -E '^PySide6==' requirements.txt" in script
    assert '"${PYSIDE6_REQUIREMENT}"' in script
    assert "--prefix=/app ${PYTHON_DEPS}" in script


def test_every_pyinstaller_route_checks_the_interpreter() -> None:
    missing = [
        name
        for name in _PYINSTALLER_SCRIPTS
        if "check_requirements(" not in (_ROOT / name).read_text(encoding="utf-8")
    ]
    assert not missing, "Scripts that freeze without checking requirements:\n" + (
        "\n".join(missing)
    )


def test_a_satisfied_requirement_passes() -> None:
    assert not _BUILD_REQUIREMENTS.unmet_requirements([Requirement(_INSTALLED_PACKAGE)])


def test_a_version_the_interpreter_does_not_hold_is_named() -> None:
    impossible = Requirement(f"{_INSTALLED_PACKAGE}==0.0.0")
    unmet = _BUILD_REQUIREMENTS.unmet_requirements([impossible])
    assert len(unmet) == 1 and "installed" in unmet[0]
    assert str(impossible) in unmet[0]


def test_a_missing_package_is_named() -> None:
    unmet = _BUILD_REQUIREMENTS.unmet_requirements([Requirement(_ABSENT_PACKAGE)])
    assert unmet == [f"{_ABSENT_PACKAGE}: not installed"]


def test_check_requirements_stops_an_unsatisfied_build(tmp_path: Path) -> None:
    (tmp_path / _BUILD_REQUIREMENTS.BUILD_REQUIREMENTS_FILE).write_text(
        f"{_INSTALLED_PACKAGE}==0.0.0\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit) as stopped:
        _BUILD_REQUIREMENTS.check_requirements(tmp_path)
    assert f"{_INSTALLED_PACKAGE}==0.0.0" in str(stopped.value)


def test_a_marker_for_another_platform_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / _BUILD_REQUIREMENTS.REQUIREMENTS_FILE
    path.write_text(
        f'{_ABSENT_PACKAGE}; sys_platform == "no-such-platform"\n', encoding="utf-8"
    )
    assert _BUILD_REQUIREMENTS.read_requirements(path) == []
