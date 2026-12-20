"""Every third-party module the repository imports comes from a declared requirement.

`create_splash.py` and `create_icons.py` imported Pillow while no requirements
file named it. A long-lived venv had it installed by hand, so nothing failed
until a fresh venv built from requirements-dev.txt stopped the Windows build
at the splash. This test reads every import in the tracked Python and fails on
one that no requirement in requirements-dev.txt, followed through
requirements.txt and every dependency they bring in, installs.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from types import ModuleType

from packaging.utils import canonicalize_name

_ROOT = Path(__file__).parent.parent.parent
# Provided inside the frozen application by PyInstaller, never by pip;
# `meridian/main.py` imports it under a guard.
_RUNTIME_PROVIDED = frozenset({"pyi_splash"})
# Imported only inside `sys.platform == "win32"` branches. On Windows they are
# installed and held to the same rule as everything else (pywin32 directly,
# pefile through PyInstaller); elsewhere they cannot be installed at all.
_WINDOWS_ONLY = frozenset({"pefile", "pythoncom", "win32com"})
_WINDOWS = "win32"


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


def _tracked_python() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "*.py"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return [_ROOT / name for name in listed]


def _local_modules() -> set[str]:
    return {path.stem for path in _ROOT.glob("*.py")} | {
        path.name
        for path in _ROOT.iterdir()
        if path.is_dir() and (path / "__init__.py").exists()
    }


def _third_party_imports() -> dict[str, set[str]]:
    """Top-level module name to the files importing it."""
    local = _local_modules()
    found: dict[str, set[str]] = {}
    for path in _tracked_python():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module] if node.module else []
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top in local or top in sys.stdlib_module_names:
                    continue
                found.setdefault(top, set()).add(path.relative_to(_ROOT).as_posix())
    return found


def _declared_distributions() -> set[str]:
    requirements = _BUILD_REQUIREMENTS.read_requirements(
        _ROOT / _BUILD_REQUIREMENTS.BUILD_REQUIREMENTS_FILE
    )
    declared: set[str] = set()
    for requirement in requirements:
        for distribution in _BUILD_REQUIREMENTS.installed_closure(requirement.name):
            declared.add(canonicalize_name(distribution.metadata["Name"]))
    return declared


def _undeclared() -> list[str]:
    declared = _declared_distributions()
    providers = metadata.packages_distributions()
    exempt = _RUNTIME_PROVIDED
    if sys.platform != _WINDOWS:
        exempt = exempt | _WINDOWS_ONLY
    offenders = []
    for module, files in sorted(_third_party_imports().items()):
        if module in exempt:
            continue
        installed_by = {canonicalize_name(d) for d in providers.get(module, [])}
        if not installed_by & declared:
            offenders.append(f"{module}, imported by {', '.join(sorted(files))}")
    return offenders


def test_every_third_party_import_is_declared() -> None:
    offenders = _undeclared()
    assert not offenders, (
        "Modules no installed requirement provides: declare the package for "
        f"each in {_BUILD_REQUIREMENTS.BUILD_REQUIREMENTS_FILE} or "
        f"{_BUILD_REQUIREMENTS.REQUIREMENTS_FILE}, then install it:\n"
        + "\n".join(offenders)
    )


def test_the_build_file_brings_in_the_runtime_file() -> None:
    build = {
        canonicalize_name(r.name)
        for r in _BUILD_REQUIREMENTS.read_requirements(
            _ROOT / _BUILD_REQUIREMENTS.BUILD_REQUIREMENTS_FILE
        )
    }
    runtime = {
        canonicalize_name(r.name)
        for r in _BUILD_REQUIREMENTS.read_requirements(
            _ROOT / _BUILD_REQUIREMENTS.REQUIREMENTS_FILE
        )
    }
    assert runtime and runtime <= build
