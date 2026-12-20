"""Hold the build interpreter to requirements.txt before anything is frozen.

PyInstaller freezes whatever the interpreter running it holds. A venv missing a
requirement yields a bundle that builds cleanly and dies at launch with
ModuleNotFoundError; a venv holding a different PySide6 from the pinned one
yields a bundle the prune rules in build_resources.py were never measured
against. Both are build failures here rather than surprises later.

`buildexe.py`, `buildinstaller.py` and `builddmg.py` all call
`check_requirements` before they build anything.
"""

from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement

REQUIREMENTS_FILE = "requirements.txt"


def read_requirements(path: Path) -> list[Requirement]:
    """The requirements in `path` that apply to this platform."""
    requirements: list[Requirement] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#")[0].strip()
        # Skip blanks and pip options such as -r or --index-url.
        if not line or line.startswith("-"):
            continue
        try:
            requirement = Requirement(line)
        except InvalidRequirement as error:
            sys.exit(f"ERROR: cannot parse '{line}' in {path.name}: {error}")
        # A marker such as sys_platform == "win32" means the package is not
        # wanted here, so its absence is correct rather than a fault.
        if requirement.marker is not None and not requirement.marker.evaluate():
            continue
        requirements.append(requirement)
    return requirements


def unmet_requirements(requirements: list[Requirement]) -> list[str]:
    """One line per requirement this interpreter does not satisfy."""
    unmet: list[str] = []
    for requirement in requirements:
        try:
            installed = metadata.version(requirement.name)
        except metadata.PackageNotFoundError:
            unmet.append(f"{requirement}: not installed")
            continue
        if not requirement.specifier.contains(installed, prereleases=True):
            unmet.append(f"{requirement}: {installed} installed")
    return unmet


def check_requirements(root: Path) -> None:
    """Stop the build unless this interpreter satisfies `root`/requirements.txt."""
    path = root / REQUIREMENTS_FILE
    if not path.exists():
        sys.exit(f"ERROR: {REQUIREMENTS_FILE} not found in {root}.")
    requirements = read_requirements(path)
    unmet = unmet_requirements(requirements)
    if unmet:
        sys.exit(
            f"ERROR: {sys.executable} does not satisfy "
            f"{len(unmet)} of {len(requirements)} requirements:\n"
            + "".join(f"    {line}\n" for line in unmet)
            + "  Bring the build interpreter in line first:\n"
            f"    {sys.executable} -m pip install -r {REQUIREMENTS_FILE}"
        )
    print(f"  All {len(requirements)} requirements satisfied.")
