# First OpenCode task — start the Vita Ren'Py runtime

Read `AGENTS.md` completely before changing anything. Then inspect the current repository and my WSL2/VitaSDK environment. Do not assume the repository is empty and do not overwrite existing work.

I want to build a PS Vita homebrew runtime for user-supplied Ren'Py games. The long-term goal is genuine Ren'Py compatibility, including released games that contain compiled `.rpyc` scripts and `.rpa` asset archives. VitaGL is the first graphics backend. The Vita's RAM and texture memory are major constraints. Read `docs/` and follow all source-of-truth and safety rules in `AGENTS.md`.

## Work to do now

### A. Feasibility research and documentation

1. Inspect the official Ren'Py documentation at https://www.renpy.org/doc/html/ and upstream source at https://github.com/renpy/renpy.
2. Inspect VitaGL's current README, Makefile, headers, source and sample programs at https://github.com/Rinnegatamante/vitaGL.
3. Inspect VitaSDK's current CMake/toolchain template and sample projects.
4. Pin exact upstream versions/tags/commits in `docs/UPSTREAM_BASELINE.md`. The currently browsed docs and release channels may not be perfectly aligned; explicitly resolve and record the exact baseline rather than mixing them.
5. Write `docs/UPSTREAM_AUDIT.md`. In particular, find the actual code paths for `.rpyc` loading, Python/Cython native modules, SDL platform calls, rendering, image decoding/cache, RPA file access and save/rollback.
6. Write `docs/architecture.md`, `docs/feature_matrix.md` and `docs/DECISIONS.md` if they do not already exist. Do not leave generic TODOs where a source inspection can answer the question.
7. End the audit with the biggest portability blockers and a go/no-go recommendation for embedding the selected Ren'Py Python/Cython runtime on Vita.

Do not run privileged Ren'Py build setup scripts or perform broad system changes. Review their requirements first. Do not compile all of Ren'Py for an unsupported Vita target yet.

### B. Minimal Vita application and VitaGL proof of concept

If VitaSDK is already configured, use it. If not, report what's missing and only install after confirming the official SDK commands and destination. Use the existing VitaSDK template/sample conventions and CMake toolchain file. Keep host tests and Vita build outputs separate.

Implement a tiny native application that:

- starts VitaGL and exits cleanly;
- draws a 960x544 background and one RGBA sprite;
- demonstrates correct alpha blending and texture coordinates;
- lets the user move the sprite with the Vita controls;
- animates opacity and scale using a monotonic timer;
- displays a simple debug mode with FPS/frame time and layer count;
- can switch to stress scenes with 1, 10, 30, 60 and 100 sprites/layers;
- logs errors and key resource statistics.

Inspect VitaGL's actual supported API before choosing calls. Build with correctness/debug/profiling settings, not speedhack flags. Handle the `libshacccg.suprx` prerequisite as a documented external console setup requirement. Never bundle that file.

### C. Asset preprocessor prototype (host-side only, if time permits after A/B)

Create a small CLI that scans a test game folder and emits an image inventory report (format, width, height, alpha, animation, estimated decoded RGBA bytes). Do not modify the source game. Do not convert everything to JPEG. Add deterministic cache key/manifest design and test it with synthetic images. Do not claim RPA support until it works with tests for actual archive variants.

## Required engineering behaviour

- Make small changes and keep the project buildable after each stage.
- Before each major implementation decision, inspect upstream source; record the file path and rationale.
- Treat unsupported shader/API/format behaviour as an open issue until tested on real hardware.
- Do not fabricate performance results. Label host, Vita3K and physical Vita results separately.
- Run available host tests and the Vita cross-build. If a physical Vita is not connected, say so plainly.
- Keep all original game assets untouched and all preprocessing output in a separate cache.
- Do not use copyrighted commercial game assets as repository fixtures. Create synthetic fixtures instead.

## Acceptance criteria for this first task

- The repo has a clear, documented architecture and pinned upstream baseline.
- The upstream audit explains how released `.rpyc` and `.rpa` games can be loaded, or states precisely what remains unknown.
- A minimal VitaSDK/VitaGL project builds into a Vita executable (and VPK if the sample toolchain supports packaging in this environment), or there is a precise blocker log.
- The VitaGL demo source and benchmark scenes exist, even if hardware testing is pending.
- A test report distinguishes host tests, cross-compilation, packaging, emulator tests and physical-console tests.

At completion, summarize changed files, commands, actual results, unresolved blockers, and the next smallest implementation task. Do not start the full Ren'Py port in this task.
