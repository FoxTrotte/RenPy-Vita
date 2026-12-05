# How the picker tells a game's Ren'Py version and Python

`app/game_library.c` (`detect_versions`) answers two questions for every game
folder, without running anything in it:

- **the Python** the game was built for: 2 runs on `renpy7.bin` (Ren'Py
  7.8.7), 3 on `eboot.bin` (Ren'Py 8.5.3). This is the decision that matters.
- **the Ren'Py version** that shipped with it: shown in the picker, and it
  tells Ren'Py 6 (not supported yet, `RENPY7_PLAN.md` §4) from Ren'Py 7.

Each answer comes from the strongest evidence present. `GameEntry.detected_by`
names the files that decided ("version: vc_version.py; python: lib/"), and the
picker writes it to `log.txt` for every game, so a wrong answer can be traced
from a device log.

Researched 2026-12-05 against every release tag of
https://github.com/renpy/renpy (607 tags, 6.7.1b to 8.6.2.26112614) and the
owner's 12 test games (TEST_REPORT 7dp).

## Where upstream keeps the version

| Ren'Py | `renpy/__init__.py` | `renpy/vc_version.py` (written at build time) |
|---|---|---|
| 6.7 - 6.12.0 | `version = "Ren'Py 6.10.2d"` | absent |
| 6.12.2 - 7.4.9 | `version_tuple = (7, 3, 5, vc_version)` | `vc_version = 606` |
| 7.4.10 - 7.5.x / 8.0.x | `if PY2: version_tuple = (7, 5, 3, ...)` `else: version_tuple = (8, 0, 3, ...)` | `vc_version = 22090809` |
| 7.6.0 / 8.1.0 | the same with `VersionTuple(7, 6, 0, ...)` / `VersionTuple(8, 1, 0, ...)` | `vc_version = 23051307` |
| 7.6.1+ / 8.1.1+ (to 8.6) | `VersionTuple(*(int(i) for i in version.split(".")))` (8.6: `version_dict["semver"]`) | `version = '8.3.7.25031702'` |

From 7.4.10 to 8.1.0 one source tree served both Pythons, so `__init__.py`
holds a 7.x and an 8.x version and only the Python picks between them (ZATO
and Twofold, TEST_REPORT 7dn; South Scrimshaw, 7do). From 7.6.1 the version in
`vc_version.py` is per build: a 7.x build says 7.x.

Some games ship the engine as bytecode only (`renpy/*.pyc`, no `.py`:
Summertime Saga 21). The version string is then read from
`renpy/vc_version.pyc` (marshal keeps it as plain ASCII).

## The Python, strongest evidence first

1. `lib/`: `py3-*`, `python3.*` -> 3; `py2-*`, `python2.7`, `pythonlib2.7`
   and the pre-7.5 platform folders (`windows-i686`, `linux-x86_64`,
   `darwin-x86_64`, `mac-*`) -> 2. The `py{major}-` names start at 7.5.0
   (`launcher/game/distribute.rpy`).
2. `renpy/` bytecode: `renpy/__pycache__/` -> 3; `renpy/__init__.pyc` by its
   magic number (2.7 = 62211, every Python 3 = 3000-3999); `__init__.pyo` -> 2.
3. The index of the smallest `.rpa`: the launcher pickles it with
   `HIGHEST_PROTOCOL`, 2 under Python 2, 5 under Ren'Py 8. Python 2 cannot read
   protocol 3+, so a protocol-5 index means Python 3 even if `lib/` says 2.
   (`.rpyc` files decide nothing: both engines write protocol 2.)
4. `game/cache/bytecode-27.rpyb` -> 2, `bytecode-39.rpyb`/`-312` -> 3 (plain
   `bytecode.rpyb` is written by either).
5. The version, when one source names it (Ren'Py 8 is Python 3, older is 2).
6. Last resort: `game/script_version.txt` / `script_version.rpy`.

## The version

1. `renpy/vc_version.py` `version = '...'`.
2. `renpy/vc_version.pyc` / `.pyo`: the only `N.N.N.N` string in it.
3. `renpy/__init__.py`: a `version_tuple` in either form (with two, the one
   for the game's Python), else `version = "Ren'Py 6.x"`.
4. With none of these, a Python 2 game is still known to be Ren'Py 7 when
   `lib/py2-*` is present (7.5+ only), or when `script_version` is 7.x (a
   Python 2 engine is at most 7.8 and at least the `script_version`). Otherwise
   it may be Ren'Py 6 and stays "not supported yet".

## `script_version` is not the engine version

`script_version.txt` holds `repr(renpy.version_tuple[:-1])` of the launcher
that built the game, unless the project already had one. Developers keep an
old one so that Ren'Py keeps old behaviour (`_set_script_version` in
`renpy/common/00compat.rpy`). Methods ships Ren'Py 8.3.0 (Python 3) with
`(7, 3, 5)`; Echo ships 7.2.2 with `(6, 99, 8)`. It is used only as a lower
bound and as the last resort for the Python.

## Checks

- `tests/host/test_game_library.py`: one fixture per era and per fallback.
- Every upstream release tag rebuilt as a fake game (its real `__init__.py`,
  the `vc_version.py` its build writes), with and without `lib/`: 1214 of
  1214 right. The detection before 2026-12-05 misread 146 (6.7-6.12.0,
  7.6.0/8.1.0).
- The owner's 12 games, as shipped, without `lib/`, and with `game/` only:
  the Python right in all 36; versions as listed in TEST_REPORT 7dp.

Not covered: macOS-only builds (the game inside `Game.app/Contents/Resources/
autorun`) and Android APK extractions; neither layout has been seen yet.
