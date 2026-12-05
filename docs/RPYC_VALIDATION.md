# RPYC2 compiled-script validation

Status: **container format validated against 585 upstream-produced files.**
No runtime integration yet; this document records the format, the reader and
the evidence.

## Why this matters

Released Ren'Py games usually ship compiled `.rpyc` files without `.rpy`
source. The runtime therefore cannot depend on parsing text scripts. It must
read the exact upstream container and pickle format.

`.rpyc` is **not** a Windows PE binary. It is a platform-independent data
format. The Windows engine binaries (`renpy.exe`, DLLs) are replaced; `.rpyc`
is consumed directly. See `docs/DECISIONS.md` D-016.

## Format (pinned Ren'Py 8.5.3)

Defined by `renpy/script.py` in the pinned tree
(`39895c1e017f0b36ffea2447d97eccd69d76ee1c`, tag `8.5.3.26051504`).

```
offset 0    b"RENPY RPC2"                    RPYC2_HEADER (10 bytes)
offset 10   slot record 1  struct "III"      (slot, start, length)
offset 22   slot record 2  struct "III"
offset 34   slot record 3  struct "III"
offset 46   payload data
end - 16    MD5(source .rpy bytes + RPYC_MAGIC)
```

- Slot numbers are 1-based. A record with `slot == 0` ends the table.
- `start` and `length` are byte offsets/lengths of a **zlib stream**.
- Slot 1 is the pickled `(data, statements)` before static transforms.
- Slot 2 is the same after static transforms. The loader tries slot 2 first,
  then slot 1 (`renpy/script.py`, `load_appropriate_file`).
- `RPYC_MAGIC` for 8.5.3 is `b"_2025-07-06"`. It changes between releases.
- `script_version` for 8.5.3 is `5003000` (`renpy/__init__.py`).
- Legacy pre-RPYC2 files are a single zlib stream (slot 1 only); the reader
  supports them for completeness.

The payload is a pickle whose top-level object is `(data, stmts)`, where
`data` is a dict containing at least `version`, `key` and
`deferred_parse_errors`, and `stmts` is the statement list.

## Reader

Implemented in `tools/rpyc/`:

- `container.py` — header/slot validation, bounds checks, zlib decompression
  with a size cap, trailing digest, legacy layout, source-digest verification.
- `pickle_scan.py` — a **non-executing** pickle inspector. It walks opcodes
  with `pickletools.genops`, reconstructs plain dicts/lists/tuples/scalars, and
  turns every `GLOBAL`, `STACK_GLOBAL`, `REDUCE`, `NEWOBJ` and `BUILD` into an
  inert `Opaque` value. Nothing is imported, instantiated or called.
- `__main__.py` — `python3 -m tools.rpyc <file>`.

Safety limits: 64 MiB per decompressed slot, 2,000,000 opcodes, 1,000,000
container items. A decompression bomb is rejected before allocating the full
output.

The inspector deliberately does **not** reconstruct Ren'Py objects. Reading
`data["version"]` and `data["key"]` is enough to check compatibility and to
prove the container. Full statement loading remains part of the runtime port.

## Validation corpus

Source: the official Ren'Py 8.5.3 SDK (`renpy-8.5.3-sdk.zip`, downloaded from
`https://www.renpy.org/dl/8.5.3/`). The SDK is a legitimate, freely
distributed upstream artifact and is not committed to this repository.

Corpus result over all `.rpyc` entries in the SDK:

| Check | Result |
|---|---|
| Files parsed | **585 / 585** |
| Failures | 0 |
| Script versions | `5003000` × 585 |
| Slot layouts | `(1, 2)` × 585 |
| Keys | `unlocked` |
| Top-level `(dict, list)` | yes for all |
| Source digests verified | 580 |
| Digest mismatches | 1 (`launcher/skin/skin.rpyc`) |
| Missing digests | 0 |

The single mismatch is a genuine stale build artifact, not a parser bug: the
shipped `launcher/skin/skin.rpy` begins with a UTF-8 BOM, and no variant
(raw, BOM-stripped, CRLF-normalised) hashes to the stored digest. Upstream
Ren'Py itself would detect the mismatch and recompile from `.rpy` at runtime.
This is exactly the behaviour the digest check exists to report.

Real launcher project inventory (`--inspect-scripts`):

```text
scripts   : 235 .rpyc, 235 .rpy, 0 .rpa
script chk: 235/235 parsed, version(s) 5003000 x235
  script keys: unlocked
```

Single-file example (`launcher/game/ability.rpyc`):

```text
format=rpyc2 size=1192 slots=[1, 2] digest=ea6e7dac36607360e52b4bc2f1dbabac
slot=2 payload=858 protocol=5 opcodes=165
script_tuple=True version=5003000 key='unlocked'
data_keys=['deferred_parse_errors', 'key', 'version']
globals=['builtins.list', 'collections.defaultdict', 'renpy.ast.Init',
         'renpy.ast.PyCode', 'renpy.ast.Python', 'renpy.ast.Return']
```

The `globals` list is the set of classes the script depends on. It is useful
for compatibility triage and does not require executing the pickle.

## Class surface

Because the pickle opcode stream names every class it references, the tool can
report which `renpy.ast.*` node types a game actually uses without
reconstructing or executing anything. `--inspect-scripts` aggregates this
across a game:

```text
script chk: 2/2 parsed, version(s) 5003000 x2
  script keys: unlocked
  script classes: Menu x2, Say x2, Init x1, Jump x1, Return x1,
                  Scene x1, Screen x1, Show x1
```

Counts are **per script that references the class**, not per AST node. A script
containing ten `Say` statements still counts once. This is deliberate: it
measures feature breadth, not script size, and it stays bounded.

The manifest records the full histogram:

```json
"scripts": {
  "classes": {"renpy.ast.Menu": 2, "renpy.ast.Say": 2, "renpy.ast.Scene": 1},
  "version_mismatch": false
}
```

`version_mismatch` becomes `true` when a game ships scripts compiled by more
than one Ren'Py version, which is a real compatibility hazard.

## Object graph reconstruction

`reconstruct_pickle` goes one step further than the class histogram: it rebuilds
the object graph the pickle describes. `NEWOBJ`, `NEWOBJ_EX`, `REDUCE`, `INST`
and `OBJ` become an inert `PickleObject` holding the class name, constructor
arguments and — after `BUILD` — the object state. `APPEND`/`SETITEM` data is
kept in `listitems`/`dictitems`.

Nothing is imported or called. A class whose `__init__` and `__setstate__`
raise still reconstructs cleanly, which is asserted by the tests. Object
identity is preserved through the pickle memo, so cyclic graphs terminate.

`--tree` prints the result:

```bash
PYTHONPATH=. python3 -m tools.rpyc game/script.rpyc --tree
```

```text
  tree:
    [2]
      {3}
        'version':
          5003000
        'key':
          'unlocked'
        'deferred_parse_errors':
          None
      [7]
        renpy.ast.Say
        renpy.ast.Say
        renpy.ast.Menu
        ...
```

This is the **shape of the pickle**, not a reconstructed Ren'Py AST. Field
names are whatever the upstream `BUILD` state contains, and no statement is
executed. It exists so the runtime can inspect a game's statements without
unpickling untrusted data, and so fixtures can be checked structurally.

## Tests

`tests/host/test_rpyc.py` (19 tests) covers slot parsing, offsets, round-trip
decompression, slot preference, legacy files, bounds/duplicate/truncated
rejection, decompression limits, digest verification, and a malicious pickle
that would run `os.system("touch ...")` — the test asserts the file is not
created.

`tests/host/test_scripts.py` (7 tests) covers the bounded inventory, corrupt
scripts, truncation, symlink skipping and the `renpy.*` class surface.

`tests/host/test_pickle_graph.py` (13 tests) covers `NEWOBJ`/`BUILD`
(protocol 2 and 5), `REDUCE`, mapping items, cyclic objects and lists, the
guarantee that `__init__`/`__setstate__` never run, `scan_pickle`
compatibility, the tree formatter (fields, cycles, depth limit) and the
`--tree` CLI.

The optional real-fixture test runs only when a file is supplied:

```bash
RENPY_RPYC_FIXTURE=/path/to/script.rpyc \
  PYTHONPATH=.:tests/host python3 -m unittest tests.host.test_rpyc -v
```

## Commands

```bash
# Inspect one file or a directory tree.
PYTHONPATH=. python3 -m tools.rpyc game/script.rpyc

# Inventory a game folder, including compiled-script metadata.
python3 -m tools.asset_prep /path/to/game --inspect-scripts

# Host tests (no VitaSDK required).
PYTHONPATH=.:tests/host python3 -m unittest discover -s tests/host -p 'test_*.py'
```

## Limitations

- The reader rebuilds the pickle's object graph but does not execute
  statements and does not produce a semantic Ren'Py AST.
- `.rpy` compilation is not implemented; source-only games still need the
  upstream compiler path.
- Digest verification needs the original `.rpy`. Without it, only the stored
  digest is reported.
- Only the 8.5 `RPYC_MAGIC` is mapped. Other Ren'Py versions must add their
  magic before digest checks are meaningful.
- `.rpa` archives are handled by the separate `tools/rpa` reader, not here.
- Validation used the official SDK, not a commercial game corpus. Commercial
  games must be checked with the same tool before claiming compatibility.
