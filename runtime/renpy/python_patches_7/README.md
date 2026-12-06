# Patches to Ren'Py 7.8.7's Python (D-068)

Applied by `tests/device/renpy7_native/pack_renpy7_zip.sh` to the staged copy
that becomes `renpy7.zip` (`patch -p1 -d <stage>`, name order; paths start
with `renpy/`). The pinned tree `r7/renpy-src` is never modified.
`tools/prepare_games.py` (`apply_engine_patches`, D-073) applies the same
patches, in Python, to its copy of renpy.org's Ren'Py 7.8.7, so a game loads
on the PC as on the Vita; keep them plain `diff -u` (exact context). Each patch
is a `diff -u` against the pinned file and says why it exists; preference
goes to upstream's own later fix, as here.

| Patch | File | Why |
|---|---|---|
| `0001-im-composite-empty.patch` | `renpy/display/im.py` | 7.8.7's `im.Composite` reads `self.images[0]` for the oversample factor, so an empty Composite (accepted by 7.3 and earlier) raises `IndexError`; Summertime Saga defines one (TEST_REPORT 7cq). Upstream's later fix (`... if self.images else 1`, in the 8.5.3 tree). |

Functions games call that 7.8.7 removed are restored at run time instead
(`ENGINE_COMPAT` in `runtime/python/vita_launcher.py`), as for Ren'Py 8.
