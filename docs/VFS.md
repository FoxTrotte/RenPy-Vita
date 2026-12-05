# Virtual game filesystem

Status: **read-only host implementation with tests.** No Vita-side provider and
no integration with the runtime yet.

## Why

Ren'Py game scripts never distinguish "a loose file on disk" from "a member of
an `.rpa` archive". They call `renpy.loadable`, `renpy.open_file` and
`renpy.list_files`, and the engine resolves both through one namespace. The
runtime must reproduce that namespace, including its ordering and
case-handling, or assets will appear missing.

Reference: `renpy/loader.py` and `renpy/exports/loaderexports.py` in the pinned
tree (`39895c1e017f0b36ffea2447d97eccd69d76ee1c`).

## Semantics reproduced

From `load()`, `load_core()`, `loadable_core()`, `scandirfiles()` and
`listdirfiles()`:

| Behaviour | Implementation |
|---|---|
| Path normalisation | `re.sub(r"/+", "/", name).lstrip("/")` |
| Loose-file case folding | NFC-normalise then lower-case; canonical case is restored |
| Lookup order | loose file first, then archives |
| Archive order | `arc_files.sort(reverse=True)` — descending by path-without-extension |
| Archive extensions | `.rpa`, `.rpi` |
| Archive files are not game files | excluded from `list_files()` |
| Excluded names | `cache/`, `saves/` |
| Hidden entries | names starting with `.` are skipped |
| Symlinks | never followed |
| `list_files()` order | sorted logical paths |

`force_archives=True` mirrors `renpy.config.force_archives`: loose files are
skipped and only archives are searched.

The upstream `lower_map` is built only from loose files
(`index_files()`), so an archive member with different case does not resolve
case-insensitively unless a loose file with that name exists. The provider
reproduces this deliberately rather than "improving" it.

## API

```python
from tools.vfs import GameFilesystem

fs = GameFilesystem("path/to/game")   # usually the game/ directory
fs.list_files()                       # ('audio/theme.ogg', 'images/bg.png', ...)
fs.loadable("IMAGES/BG.PNG")          # True (loose file, case-folded)
fs.resolve("images/hero.png")         # VfsEntry(source='archive', archive='archive.rpa')
fs.read("images/hero.png")            # bytes, bounds re-checked
```

`VfsEntry` records `logical_path`, `source` (`loose`/`archive`), `size`,
`archive` and `physical_path`.

## CLI

```bash
python3 -m tools.vfs /path/to/game --list
python3 -m tools.vfs /path/to/game --read images/bg.png
python3 -m tools.vfs /path/to/game --json --list
python3 -m tools.vfs /path/to/game --no-archives --list
```

Example:

```text
root    : /tmp/opencode/vfs-demo/game
files   : 4
archives: archive.rpa
         132  [archive.rpa] audio/theme.ogg
          50  [loose] gui.rpyc
          93  [loose] images/Bg.PNG
          82  [archive.rpa] images/hero.png
```

`--read IMAGES/bg.png` reports `source : loose` and the canonical path
`images/Bg.PNG`.

The asset inventory CLI can enumerate images through the same view:

```bash
python3 -m tools.asset_prep /path/to/game --cache-dir /tmp/cache --scan-archives
```

```text
vfs       : 4 files (2 loose, 2 archived)
png      32x18     yes   no            2304  images/Bg.PNG
png      16x16     yes   no            1024  images/hero.png
```

Without `--scan-archives` the inventory walks loose files only and would miss
`images/hero.png`. With it, archive members are inspected in memory and the
manifest records `source_path` as `archive.rpa:images/hero.png`.

## Safety

- The provider is read-only; it has no write, rename or delete path.
- Logical paths are validated with `tools.rpa.archive.is_safe_logical_path`
  before any lookup: absolute paths, `..`, backslashes, drive letters and NUL
  bytes are rejected.
- Loose reads re-resolve the physical path and assert it stays inside the game
  root.
- Archive reads go through `read_entry`, which re-checks every segment bound.
- Entry reads are capped (256 MiB default); archives are capped (512 MiB) and
  archive count is capped (64), each with a recorded warning.
- A corrupt archive produces a warning and is skipped; it does not abort the
  scan.

## Tests

`tests/host/test_vfs.py` — 30 tests:

- path normalisation and NFC case folding;
- loose reads, missing files, size limits;
- archive listing and reads;
- loose-over-archive precedence and `force_archives`;
- descending archive search order;
- `cache/`, `saves/`, hidden entries and symlinks excluded;
- traversal rejection;
- corrupt archives reported as warnings;
- CLI summary, `--list`, `--read`, `--json`, `--no-archives`.

## Limitations

- Host-only. The Vita runtime needs the same semantics in C against VitaSDK
  file APIs, and it must not hold whole archives in memory.
- Whole archives are read into memory for indexing. Large games will need a
  seek-based index reader.
- No translation-prefix search (`get_prefixes`, `tl=True`). Translation and
  common-directory overlays are not modelled yet.
- No Android APK source, no remote/HTML5 file source, no `config.file_open_callback`.
- Case-insensitivity is only modelled for loose files, matching upstream; this
  is a known source of confusion when comparing against desktop behaviour.
- No caching of decoded/loaded bytes; the provider returns fresh `bytes`.
