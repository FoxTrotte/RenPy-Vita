#!/usr/bin/env python3
"""Run upstream Ren'Py's setup.py in `generate` mode and dump its module list.

Upstream's own build description (setup.py + scripts/setuplib.py) is the
source of truth for which native modules exist, which extra C sources each
one needs, and which Cython flags are used. This script does not copy that
list; it executes setup.py with `RENPY_STATIC=1` (upstream's static-linking
mode, which renames `PyInit_x` to `PyInit_<package>_x`) and records the
resulting `setuplib.extensions` as JSON for the cross-compile step.

Usage (run from anywhere; the source tree must be a scratch copy because
setup.py writes tmp/gen3-static/ inside it):

    RENPY_STATIC=1 RENPY_CYTHON=/path/to/cython \
      python3 collect_extensions.py /path/to/renpy-copy out.json
"""

import json
import os
import sys


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)

    src = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])

    if "RENPY_STATIC" not in os.environ:
        raise SystemExit("RENPY_STATIC must be set: static init names are required on the Vita")

    # setup.py resolves its base directory from sys.argv[0] and chdirs there.
    sys.argv = [os.path.join(src, "setup.py"), "generate"]
    sys.path.insert(0, src)

    import importlib.util

    spec = importlib.util.spec_from_file_location("renpy_setup", sys.argv[0])
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    setup.main()

    import setuplib  # imported by setup.py from scripts/

    modules = []
    for ext in setuplib.extensions:
        modules.append(
            {
                "name": ext.name,
                "sources": [os.path.join(src, s) for s in ext.sources],
                "include_dirs": [os.path.join(src, d) for d in ext.include_dirs],
                "define_macros": [list(m) for m in ext.define_macros],
                "language": ext.language or "c",
                "extra_compile_args": list(ext.extra_compile_args),
                "libraries": list(ext.libraries),
            }
        )

    with open(out, "w") as f:
        json.dump({"source": src, "modules": modules}, f, indent=1)

    print(f"collected {len(modules)} extension modules -> {out}")


if __name__ == "__main__":
    main()
