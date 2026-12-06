<p align="center">
  <img src="assets/vita/artwork/pic0.png" alt="RenPy-Vita" width="480">
</p>

<h1 align="center">RenPy-Vita</h1>

<p align="center"><b>Run Ren'Py 8 and 7 games on your PS Vita.</b></p>

<p align="center">
  <a href="LICENSE"><img alt="Licence: GPL-3.0-or-later" src="https://img.shields.io/badge/licence-GPL--3.0--or--later-blue"></a>
  <img alt="Platform: PS Vita homebrew" src="https://img.shields.io/badge/platform-PS%20Vita%20homebrew-lightgrey">
  <img alt="Status: work in progress" src="https://img.shields.io/badge/status-work%20in%20progress-orange">
</p>

---

RenPy-Vita is a homebrew app for the PlayStation Vita that plays visual
novels made with [Ren'Py](https://www.renpy.org/). Copy the PC version of a
game to your memory card, pick it from the list and play.

<p align="center">
  <img src="docs/images/game-library.png" alt="The RenPy-Vita game library on a PS Vita: a list of games, with the selected game's icon, size, playtime, Ren'Py version and status on the right" width="720">
  <br>
  <sub>The game library, on a PS Vita.</sub>
</p>

This project was meant to be a small project to test out vibecoding for the
Vita with Claude, and it turned out to be a much bigger task than
anticipated!

It is not a remake of Ren'Py. It runs **the real Ren'Py engine**, ported to
the Vita, so games behave the way their authors wrote them:

- **Ren'Py 8** games run on Ren'Py 8.5.3, with Python 3.12.
- **Ren'Py 7** games run on Ren'Py 7.8.7, with Python 2.7.

The app recognises which engine each game needs on its own. A game's copy on
the Vita changes only the way Ren'Py changes a game it runs on a PC: Ren'Py
writes its caches into the game's `game/cache/` folder, and Ren'Py 7 compiles
scripts again when their `.rpyc` is out of date. Anything else the app
prepares for the Vita (converted movies, for example) is stored separately and
can be deleted at any time.

> [!NOTE]
> RenPy-Vita is a work in progress. Many games play well, but the Vita has far
> less memory and processing power than a PC, and large or effect-heavy games
> can be slow, freeze, or run out of memory. See
> [Tested games](#tested-games) and [Limitations](#limitations).

## Features

- **Game library**: lists every game on the memory card with its title,
  icon, Ren'Py version and playtime, and explains why a game cannot run when
  it cannot.
- **Ren'Py 8 and Ren'Py 7**, detected automatically from the game's files
  ([how](docs/VERSION_DETECTION.md)).
- **Compiled scripts and archives**: `.rpyc`, `.rpy` and `.rpa` files are read
  as they are; no unpacking needed.
- **Music, sound and voice** through Ren'Py's own audio mixer.
- **Movies**: H.264 up to 720p plays on the Vita's hardware decoder. Other
  movies are converted once, on the Vita or much faster
  [on a PC](#movies).
- **Controls**: buttons, touchscreen (tap to click, drag and drop) and the
  Vita's system keyboard for name inputs.
- **In-game menu** on the Select button: continue, restart the game, or go
  back to the library.
- **Big games**: options to load images at half size, a larger memory mode,
  and on-demand script loading for Ren'Py 7 games that would not fit
  otherwise.

## Tested games

Results on a physical PS Vita (firmware 3.73, stock clocks). "Plays" means a
real play session went through without a blocking problem; it is not a
guarantee for the whole game.

| Game | Ren'Py | Result |
|---|---|---|
| Methods | 8.3.0 | Plays smoothly |
| Just Kiss Her Already | 8.2.3 | Played to the end |
| Portrait of a Ghost | 8.2.1 | Plays without problems |
| WaniGame (demo) | 8.3.7 | Plays, movies included; its drawing minigame is slow |
| Summertime Saga 21.0 (preview) | 8.5.3 | Plays; long loading times |
| Echo | 7.2.2 | Plays smoothly; save and load work |
| Butterfly Soup | 7.3.5 | Plays; saves load; first start takes a few minutes |
| Summertime Saga 0.20.16 | 7.3.5 | Plays; slow start |
| Lake of Voices | 7.0.0 | Runs, but slowly with freezes |
| ZATO | 8.0.3 | Plays smoothly |
| Twofold | 8.0.3 | Plays, its 3D camera scenes included; still a bit slow (very large images) |
| South Scrimshaw | 7.6.0 | Plays okay, can be slow to load scenes |

Tried a game? Reports are welcome, working or not (see
[Reporting a problem](#reporting-a-problem)).

## Requirements

- A PS Vita with homebrew enabled (HENkaku / Ensō). Developed and tested on
  firmware 3.73; the PS TV has not been tried.
- **`libshacccg.suprx`**, the Vita's shader compiler, extracted and decrypted
  on your own console (for example with
  [ShaRKF00D](https://github.com/Rinnegatamante/ShaRKF00D)). RenPy-Vita cannot
  include it: it is part of Sony's firmware. Without it, the app shows a help
  screen instead of starting.
- Free space on the memory card for the app (a 43 MB download) and your
  games.

## Installation

1. Download `RenPyVita-<version>.vpk` from the
   [latest release](https://github.com/FoxTrotte/RenPy-Vita/releases/latest)
   and install it with [VitaShell](https://github.com/TheOfficialFloW/VitaShell).
2. Install `libshacccg.suprx` if you have not already (see
   [Requirements](#requirements)).
3. Download the **PC** version of a Ren'Py game (the Windows, Linux or
   "PC/Mac" zip, not the Android one) and unzip it.
4. Copy the whole game folder, the one containing `game/` (and usually
   `renpy/` and `lib/`), into **`ux0:data/RenPy-Vita/games/`**. One folder per
   game:

   ```text
   ux0:data/RenPy-Vita/games/
   ├── MyGame-1.0-pc/
   │   ├── game/
   │   ├── lib/
   │   ├── renpy/
   │   └── MyGame.exe
   └── AnotherGame-2.1-pc/
       └── ...
   ```

   A zip that unpacks into one extra folder level is fine too.
5. Start RenPy-Vita and pick a game.

The first start of a **Ren'Py 7** game compiles its scripts for the Vita and
can take several minutes; later starts are much faster. A PC can do that
first-start work in seconds (see below).

### Preparing games on a PC

This step is optional: RenPy-Vita does all of it on the Vita by itself. For
games over about 700 MB, and especially Ren'Py 7 games, preparing them on a
PC is recommended, because it is much faster.

Two things are much faster on a PC than on the Vita:

- **Movies.** The Vita's hardware plays H.264 movies up to 1280x720, and those
  play as they are. Every other movie (WebM, Ogg, MPEG `.mpg`, or H.264 that is
  bigger, such as 1080p, or 10-bit) is converted once to H.264 at up to
  960x544, keeping the frame rate and the audio. RenPy-Vita can do this on the
  Vita, but that is slow for games with many movies.
- **The first start of Ren'Py 7 games.** The scripts are compiled for Ren'Py
  7.8.7 and the start-up caches are written. Summertime Saga 0.20 takes about
  20 seconds on a PC, where its first start on the Vita spent about 5 minutes
  on this.

To prepare games on a PC:

1. Download `RenPy-Vita-<version>-prepare-games.zip` from the
   [latest release](https://github.com/FoxTrotte/RenPy-Vita/releases/latest)
   and unzip it anywhere. It holds only the two scripts and the files they
   run (a copy of the whole repository works too).
2. Start the script for your system:
   - **Windows:** drag your game folders onto `prepare-games.bat`, or
     double-click it and drag them into its window.
   - **Linux and macOS:** run `./prepare-games.sh "path/to/MyGame-1.0-pc"`, or
     run it with no arguments and drag the folders into the terminal.

   In the window, press Enter after each folder you drop; press Enter once
   more, on an empty line, to start. You can also drop the folder that holds
   all your games.
3. Copy what the script puts in `RenPy-Vita-cache/` (next to the scripts) into
   `ux0:data/RenPy-Vita/cache/` on the Vita. Each game gets a folder named
   after the game's folder, for example
   `ux0:data/RenPy-Vita/cache/MyGame-1.0-pc/`.
4. Start the game from RenPy-Vita. It finds the prepared files by itself.

The first run downloads what it needs into `.renpy-vita-tools/`, once:

| Download | Size | Needed for |
|---|---|---|
| Python 3.12 | 11 MB (Windows), 25-70 MB (Linux, macOS) | everything, if the computer has no Python 3.8+ |
| FFmpeg | 20-90 MB | movies, if the computer has no FFmpeg 5.1+ with libx264 (on macOS it is installed with Homebrew) |
| Ren'Py 7.8.7 SDK, from renpy.org | 155 MB | Ren'Py 7 games |

Every download is checked against a fixed SHA-256 before it is used. The
games' own files are only read. To undo, delete a game's folder in the cache.
Ren'Py 8 games only need their movies prepared.
`tools/convert_movies.py` still converts a single game's movies on its own.

## Controls

**Game library**

| Button | Action |
|---|---|
| D-pad / left stick | Move |
| L / R | Previous / next page |
| ✕ | Play (or explain why a game cannot run) |
| △ | Options: rescan games, convert movies, images at half or full size |
| ○ | Back |

**In a game** (Ren'Py's own controller bindings, plus a few for the Vita)

| Button | Action |
|---|---|
| D-pad / left stick | Move between choices and buttons |
| ✕ | Select / advance the dialogue |
| ○ / Start | Game menu (save, load, preferences) |
| L | Roll back |
| Select | RenPy-Vita menu: continue, restart, back to the library |
| △ | Open the keyboard when the game asks for text |
| Touchscreen | Tap to click, hold and drag to drag |

## Limitations

- **Ren'Py 8 games run better than Ren'Py 7 games.** So far, Ren'Py 8 games
  have been noticeably smoother and more stable. The Ren'Py 7 engine was
  added later and does not have every optimisation yet.
- **Ren'Py 7 games are slow to load.** The first start of a Ren'Py 7 game
  compiles its scripts for the Vita's engine and writes start-up caches,
  which adds several minutes for a big game (about 5 minutes for Summertime
  Saga 0.20). Later starts skip this, but a big game still takes a few
  minutes to start (Summertime Saga 0.20: about 3.5).
  [Preparing the game on a PC](#preparing-games-on-a-pc) does the first-start
  work in seconds.
- **Installing the VPK takes a while.** The app carries two complete engines,
  one for Ren'Py 8 games and one for Ren'Py 7 games, each with its own copy
  of Ren'Py and Python: 821 files, about 50 MB once unpacked. VitaShell
  unpacks and writes every one of them to the memory card, and the Vita
  writes many small files slowly.
- **Ren'Py 6** games and older are not supported yet.
- **Memory**: the Vita has 512 MB of RAM, shared with its system, for the
  engine, the game and its images. Big games can be slow or run out of
  memory; the half-size image option (which is the default) helps.
- **Very large images** (2560x1440 and up, or sprites drawn as stacks of
  full-size layers) take about a second each to decode on the Vita. The app
  loads upcoming images in the background while you read, but clicking
  through quickly can still bring short pauses.
- **Ren'Py's 3D stage**: the camera, perspective and depth placement
  (`zpos`) work; depth testing between images (`gl_depth`) does not.
- **Not supported**: Live2D, games that ship their own compiled Python
  modules (`.pyd`/`.so`), Steam features and achievements, anything that
  needs the internet.
- **Movies inside `.rpa` archives** are not converted yet, on the Vita or on
  a PC. If the hardware cannot play them, they are decoded in software and
  usually stutter.
- **Game preparation on macOS** (`prepare-games.sh`) has never been tested,
  so it is not known whether it works there. It has been run on Windows and
  Linux.
- **Android builds** (APK) are not supported; use the PC version of a game.
- Performance varies a lot between games, and many custom effects and shaders
  have not been tested yet.

## Reporting a problem

The app writes a log to `ux0:data/RenPy-Vita/log.txt`; Ren'Py's own log is in
the game's folder (`log.txt`). Please attach both, and say which game and
version you ran and what happened. If the app crashed, the Vita may also have
written a crash dump (`ux0:data/psp2core-*.psp2dmp`).

## Building from source

The app is built in Linux or WSL2 with [VitaSDK](https://vitasdk.org/). Ren'Py
8 and 7, CPython 3.12 and 2.7, FFmpeg, VitaGL and the other libraries are
built from pinned upstream sources by the scripts in `tests/device/`, into a
`build-cpython/` folder next to this repository (about 6 GB, not in git):

| Step | Guide |
|---|---|
| CPython 3.12 for the Vita | [docs/CPYTHON_VITA_PROBE.md](docs/CPYTHON_VITA_PROBE.md) |
| Ren'Py 8 native modules and libraries | [docs/NATIVE_BUILD.md](docs/NATIVE_BUILD.md) |
| Ren'Py 7 runtime (Python 2.7) | [docs/RENPY7_PLAN.md](docs/RENPY7_PLAN.md) |
| Exact versions and commits | [docs/UPSTREAM_BASELINE.md](docs/UPSTREAM_BASELINE.md) |

Then:

```bash
export VITASDK=/usr/local/vitasdk PATH="$VITASDK/bin:$PATH"
cmake -S . -B build-vita -DCMAKE_TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake"
cmake --build build-vita --parallel
# -> build-vita/RenPyVita.vpk
```

Host tests (no VitaSDK needed; some are skipped without `build-cpython/`):

```bash
python3 -m unittest discover -s tests/host
```

## How it works

- `app/`: the Vita app (game library, launcher, movie conversion,
  diagnostics) and `renpy7.bin`, the second executable for Ren'Py 7 games.
- `platform/vita/`: memory, files, input, audio and crash diagnostics on the
  Vita.
- `renderer/vitagl/`: the bridge between Ren'Py's OpenGL renderer and
  [VitaGL](https://github.com/Rinnegatamante/vitaGL).
- `runtime/`: the embedded Python and the small, documented patches the
  upstream Ren'Py engine needs on the Vita.
- `tools/`: PC-side tools (movie converter, archive and script readers,
  packaging).
- `tests/`: host tests, device test scenes and the build scripts.
- `docs/`: design decisions ([DECISIONS](docs/DECISIONS.md)), the
  [feature matrix](docs/feature_matrix.md) and the detailed
  [test report](docs/TEST_REPORT.md) with the device logs behind every result.

## Licence

RenPy-Vita is free software, licensed under the
**GNU General Public License v3.0 or later** (see [LICENSE](LICENSE)). The app
links GPL components (FFmpeg built with x264) and LGPL-3.0 VitaGL, which
together require the GPL, version 3.

Third-party components keep their own licences; see
[third_party/THIRD_PARTY_NOTICES.md](third_party/THIRD_PARTY_NOTICES.md).
Their licence texts are in [third_party/licenses/](third_party/licenses/)
and in the app, under `licenses/`.
`libshacccg.suprx` is not part of this project and is never distributed.

RenPy-Vita is not affiliated with or endorsed by the Ren'Py project or Sony
Interactive Entertainment. Games are the property of their authors: only play
games you own or that are freely distributed.

## Credits

RenPy-Vita stands on the work of:

- [Ren'Py](https://www.renpy.org/) by Tom Rothamel and contributors (MIT).
- [VitaGL](https://github.com/Rinnegatamante/vitaGL) by Rinnegatamante.
- [VitaSDK](https://vitasdk.org/) and its contributors.
- [CPython](https://www.python.org/), [SDL](https://www.libsdl.org/),
  [FFmpeg](https://ffmpeg.org/), [x264](https://www.videolan.org/developers/x264.html),
  [HarfBuzz](https://harfbuzz.github.io/), FreeType, FriBidi, libwebp,
  libpng, libjpeg-turbo, libvorbis, Opus and
  [stb](https://github.com/nothings/stb).
- The [Montserrat](https://github.com/JulietaUla/Montserrat) font (SIL OFL 1.1).

Thanks to [vita-flash-emulator](https://github.com/ibrahim-dogan/vita-flash-emulator)
by ibrahim-dogan, which inspired the look of the game library.
