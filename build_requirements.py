"""Hold the build interpreter to requirements-dev.txt before anything is built.

PyInstaller freezes whatever the interpreter running it holds. A venv missing a
requirement yields a bundle that builds cleanly and dies at launch with
ModuleNotFoundError; a venv holding a different PySide6 from the pinned one
yields a bundle the prune rules in build_resources.py were never measured
against; a venv missing a build tool such as Pillow stops part way through.
All of them are build failures here rather than surprises later.

`buildexe.py`, `buildinstaller.py` and `builddmg.py` all call
`check_requirements` before they build anything.
"""

from __future__ import annotations

import csv
import sys
from importlib import metadata
from pathlib import Path
from typing import NamedTuple

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

REQUIREMENTS_FILE = "requirements.txt"
# What a build needs: the runtime file plus the tools that freeze it and draw
# its splash and icons. The build scripts are checked against this one.
BUILD_REQUIREMENTS_FILE = "requirements-dev.txt"
INCLUDE_OPTION = "-r"
BYTECODE_SUFFIX = ".pyc"
# The installed-files list every wheel install writes into its .dist-info.
RECORD_FILE = "RECORD"
# How many missing files a refusal names per package; the count says the rest.
MISSING_FILES_SHOWN = 3


def read_requirements(path: Path) -> list[Requirement]:
    """The requirements in `path` that apply to this platform.

    An `-r other.txt` line is followed, relative to `path`, so the build file
    brings in the runtime file it names rather than stating it twice.
    """
    requirements: list[Requirement] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#")[0].strip()
        if line.startswith(INCLUDE_OPTION):
            included = line.removeprefix(INCLUDE_OPTION).strip()
            requirements.extend(read_requirements(path.parent / included))
            continue
        # Skip blanks and other pip options such as --index-url.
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


class Damage(NamedTuple):
    """What a damaged interpreter has lost and what must go before reinstalling.

    A NamedTuple rather than a frozen dataclass: the tests load this module
    from its path without registering it, which a dataclass cannot survive
    under postponed annotations.
    """

    lines: tuple[str, ...]
    remove: tuple[str, ...]


def installed_closure(name: str) -> list[metadata.Distribution]:
    """The installed distribution `name` and everything it brings in.

    PySide6 names its parts (Essentials, Addons, Pdf, WebEngine, shiboken6) as
    dependencies rather than in requirements.txt, so they are found here by
    following each distribution's own Requires-Dist. Extras are not followed;
    a marker for another platform is skipped.
    """
    seen: dict[str, metadata.Distribution] = {}
    pending = [name]
    while pending:
        name = canonicalize_name(pending.pop())
        if name in seen:
            continue
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        seen[name] = distribution
        for raw in distribution.requires or []:
            dependency = Requirement(raw)
            marker = dependency.marker
            if marker is None or marker.evaluate({"extra": ""}):
                pending.append(dependency.name)
    return list(seen.values())


def missing_files(distribution: metadata.Distribution) -> list[str]:
    """Files this distribution recorded at install time that are gone now.

    The RECORD is read directly: `Distribution.files` leaves out every
    recorded file that is missing from disk (measured on Python 3.13), which
    is exactly the set wanted here. Compiled bytecode is left out: it is
    recorded by some installers and is rebuilt on import, so its absence
    breaks nothing.
    """
    record = distribution.read_text(RECORD_FILE) or ""
    base = Path(str(distribution.locate_file("")))
    return [
        row[0]
        for row in csv.reader(record.splitlines())
        if row and not row[0].endswith(BYTECODE_SUFFIX) and not (base / row[0]).exists()
    ]


def _describe(name: str, gone: list[str]) -> str:
    shown = ", ".join(gone[:MISSING_FILES_SHOWN])
    more = len(gone) - MISSING_FILES_SHOWN
    suffix = f" and {more} more" if more > 0 else ""
    return f"{name}: {len(gone)} files missing ({shown}{suffix})"


def find_damage(requirements: list[Requirement]) -> Damage:
    """Every installed distribution the requirements rely on that lost files.

    pip removes an old package just before installing its replacement. When a
    release moves files from one package to another, as PySide6 6.12 did in
    moving its PDF and WebEngine modules out of Addons into wheels of their
    own, removing the old package deletes files the new one has just written.
    Every version then reads as satisfied while the install is broken: the
    shared PySide6/__init__.py goes, so a bare `import PySide6.QtWidgets`
    fails to load its DLLs.

    The repair removes the WHOLE family of each damaged requirement, not only
    the damaged parts: its packages share one directory, so a partial removal
    can delete what the parts left installed still need.
    """
    lines: dict[str, str] = {}
    remove: dict[str, None] = {}
    for requirement in requirements:
        family = installed_closure(requirement.name)
        damaged = False
        for distribution in family:
            gone = missing_files(distribution)
            if gone:
                damaged = True
                name = distribution.metadata["Name"]
                lines[name] = _describe(name, gone)
        if damaged:
            remove.update(dict.fromkeys(d.metadata["Name"] for d in family))
    return Damage(tuple(lines.values()), tuple(remove))


def check_requirements(root: Path) -> None:
    """Stop the build unless this interpreter satisfies `root`/requirements-dev.txt.

    Satisfies means the right versions AND every file they installed still in
    place: a damaged install passes the version check and freezes a bundle
    that dies at launch.
    """
    path = root / BUILD_REQUIREMENTS_FILE
    if not path.exists():
        sys.exit(f"ERROR: {BUILD_REQUIREMENTS_FILE} not found in {root}.")
    requirements = read_requirements(path)
    unmet = unmet_requirements(requirements)
    if unmet:
        sys.exit(
            f"ERROR: {sys.executable} does not satisfy "
            f"{len(unmet)} of {len(requirements)} requirements:\n"
            + "".join(f"    {line}\n" for line in unmet)
            + "  Bring the build interpreter in line first:\n"
            f"    {sys.executable} -m pip install -r {BUILD_REQUIREMENTS_FILE}"
        )
    damage = find_damage(requirements)
    if damage.lines:
        sys.exit(
            f"ERROR: {sys.executable} has {len(damage.lines)} damaged packages:\n"
            + "".join(f"    {line}\n" for line in damage.lines)
            + "  Remove their family, then install again"
            " (DEVELOPMENT.md, Upgrading PySide6):\n"
            f"    {sys.executable} -m pip uninstall -y {' '.join(damage.remove)}\n"
            f"    {sys.executable} -m pip install -r {BUILD_REQUIREMENTS_FILE}"
        )
    print(f"  All {len(requirements)} requirements satisfied and intact.")
