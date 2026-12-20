# Development Guide

## Prerequisites

| Requirement | Minimum | Notes |
|-------------|---------|-------|
| Python | 3.11 | `match` statements, `tomllib`, `slots=True` on dataclasses |
| pip | 23+ | |
| Qt | 6.12.1 (via the pinned PySide6) | installed automatically by pip |

Python 3.12+ is recommended. Python 3.10 and below are not supported.

## Setup

```bash
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux

pip install -r requirements-dev.txt
```

`requirements-dev.txt` installs everything in `requirements.txt` plus the test, lint and packaging tooling.

## Runtime Dependencies (`requirements.txt`)

| Package | Version | Purpose |
|---------|---------|---------|
| PySide6 | ==6.12.1 (pinned; see below) | Qt Quick UI, QML engine, media playback |
| sqlalchemy | >=2.0 | ORM and SQLite persistence |
| httpx | >=0.27 | HTTP client: async for feed polling and discovery, sync for the update check |
| defusedxml | >=0.7 | Safe XML parsing (feed content) |
| python-dateutil | >=2.9 | RSS / Atom date parsing |

`requirements.txt` is the only place these are stated: `pyproject.toml` reads its dependencies from it and `build_flatpak.sh` installs from it. PySide6 is pinned to one release rather than floored because the bundle prune rules in `build_resources.py` are measured against one wheel; a new wheel can add Qt files they have never seen. To move to a newer PySide6, follow Upgrading PySide6 below.

### Upgrading PySide6

PySide6 is one requirement installed as six packages: `PySide6`, `PySide6_Essentials`, `PySide6_Addons`, `PySide6_Pdf`, `PySide6_WebEngine` and `shiboken6`, all writing into one `PySide6` directory. Never upgrade them in place. pip removes each old package just before installing its replacement; when a release moves files between packages (6.12 moved the PDF and WebEngine modules out of Addons into wheels of their own), removing the old package deletes files a new one has just written. Every version then reads as correct while `PySide6/__init__.py` is gone, so `import PySide6.QtWidgets` fails to load its libraries and a build freezes a program that dies at launch. Upgrading 6.11.3 to 6.12.1 in place did exactly this on Windows; it is pip's behaviour, not the platform's, so treat macOS and Linux the same way.

Remove all six, then install from the new pin. From the repository root, with the venv active, on every platform:

```powershell
python -m pip uninstall -y PySide6 PySide6_Essentials PySide6_Addons PySide6_Pdf PySide6_WebEngine shiboken6
python -m pip install -r requirements-dev.txt
```

Then build; if the link audit stops the build, narrow the rule it names. A venv that was upgraded in place is caught twice: `tests/structural/test_install_integrity.py` fails the suite and `build_requirements.py` refuses to build, each naming the files lost and printing these two commands with the packages to remove.

QtWebEngine is not a separate line in `requirements.txt` because the PySide6 package brings it in as `PySide6_WebEngine`. It is still a real part of what the application loads: `MediaPlayerPanel.qml` uses a `WebEngineView` for the YouTube embed and nothing else. It is by far the heaviest component in the tree and it is why `build_flatpak.sh` sets `QTWEBENGINE_DISABLE_SANDBOX=1` and grants `--share=network`. A test run starting a `WebEngineView` prints Chromium GPU warnings on the offscreen platform; those are noise, not failures.

## Dev Dependencies (additional in `requirements-dev.txt`)

| Package | Purpose |
|---------|---------|
| pytest >=8.0 | Test runner |
| pytest-asyncio >=0.23 | Async test support |
| pytest-cov >=5.0 | Coverage enforcement |
| jsonschema >=4.20 | Validating this client's versioning rule against the published MMSP schema |
| respx >=0.21 | httpx request mocking |
| black >=24.0 | Code formatter |
| flake8 >=7.0 | Linter |
| pyinstaller >=6.10 | Frozen application builds |
| pyinstaller-hooks-contrib >=2024.0 | Third-party PyInstaller hooks |
| Pillow >=10.0 | Drawing the splash screen and the icon set (`create_splash.py`, `create_icons.py`) |
| psutil >=5.9 | Running-app detection in the installer |
| platformdirs >=4.0 | Per-user install and data paths |
| packaging >=24.0 | Version comparison for installer upgrade and repair |
| pywin32 >=311 (Windows only) | Shortcut creation and registry writes |

## Running Tests

[TESTING.md](TESTING.md) is the home for this: what a first run needs, the one command that is the whole gate, how to read its exit code, the coverage floors, running part of the suite and what a green run does not prove.

## Formatting and Linting

The in-suite assertions hold `meridian/`, `installer/`, `tests/` and every `*.py` at the repository root, so formatting only the package leaves the delivery scripts able to fail the suite. That is how `builddmg.py` drifted once already.

```bash
black meridian installer tests
black build_requirements.py build_resources.py builddmg.py buildexe.py buildinstaller.py bundle_prune.py create_icons.py create_splash.py stamp_version.py
flake8 meridian installer tests
```

The root scripts are named individually because PowerShell does not expand a `*.py` glob for a native command. `tests/structural/test_boundaries.py` is the authority on the set; run it to confirm rather than trusting the list above:

```bash
pytest tests/structural/test_boundaries.py --no-cov
```

`--no-cov` is needed because the coverage floor applies to every run, so a partial run fails on coverage alone.

## Running the App

```bash
python -m meridian.main
```

The database is created automatically at first launch, at `~/.meridian/meridian.db` on every platform (`_DEFAULT_DB_PATH` in `meridian/infrastructure/db/session.py`).

## Project Entry Point

`meridian/main.py` is the composition root. It wires all dependencies (session factory, repositories, services, scheduler, QML engine) and is excluded from coverage measurement since it contains only wiring code with no testable logic.

## Versioning

The root `VERSION` file holds the only copy of the version string. Nothing else in the repository writes it:

- `meridian/version.py` reads `VERSION` (looking beside the package and then inside it) and exposes `__version__`, falling back to `0.0.0-dev` when neither location resolves.
- `pyproject.toml` takes its dynamic version from the same file.
- `builddmg.py` and `build_flatpak.sh` read it directly; every other consumer imports `__version__` from `meridian.version`.
- `buildexe.py`, `buildinstaller.py`, `builddmg.py` and `build_flatpak.sh` all ship `VERSION` alongside the application so the frozen build resolves it at runtime.
- `stamp_version.py` rewrites the `<!--VERSION-->` tokens in the `docs/` site, which cannot read the file at render time. It is idempotent and prints only the files it changed. It also versions the site's stylesheet and script links by content (`styles.css?v=<hash>`), so a browser never pairs a new page with a cached old stylesheet.

Bumping a release is therefore one edit to `VERSION` followed by `python stamp_version.py`.

## Building

```bash
python buildexe.py           # Windows: standalone application directory
python buildinstaller.py     # Windows: MeridianSetup.exe (per-user installer)
python builddmg.py           # macOS: signed .app and DMG (needs Xcode command-line tools)
./build_flatpak.sh           # Linux: build meridian.flatpak then install it (needs flatpak and flatpak-builder)
./cleanup_flatpak.sh         # Linux: uninstall and remove all build artefacts
```

`create_icons.py` regenerates two sets: the application icons from `meridian.png`, plus every tray mark into `meridian/ui/qml/art/` (the header's from the masters in `assets/`, the foot's licence marks from the same place and its donate mark from `donate.png` at the repository root). The marks are cropped to their artwork and scaled by height, never squared, because they are pictures drawn at a button's height rather than icons. `create_splash.py` regenerates the splash screen; `buildexe.py` calls the latter for you.

None of the four builds ships PySide6 whole. `build_resources.py` names what Meridian never loads (unused Qt modules, QML modules and plugins, WebEngine's debug and devtools packs, Qt's translation catalogues, every WebEngine locale but en-US, the wheel's developer tools) and `bundle_prune.py` leaves it out: the three Python scripts generate their PyInstaller spec through it so the files are never packed; `build_flatpak.sh` runs it over the installed site-packages. Each build prints how much it left out and stops if a binary that stays links one that was dropped. Before any of that, the three Python scripts stop unless the interpreter running them satisfies `requirements-dev.txt` and through it `requirements.txt`, the PySide6 pin included, with every file those packages installed still in place (`build_requirements.py`). Adding a QML import or a Qt module the rules drop fails `tests/structural/test_bundle_prune.py` until the rule is narrowed.

See also [ARCHITECTURE.md](ARCHITECTURE.md) and [TESTING.md](TESTING.md).
