#!/bin/sh
# tools/prepare_games.py's Ren'Py 7 step on the PC twin instead of
# renpy.org's SDK (D-073):
#   RENPY_VITA_R7_COMMAND='["sh", "tests/device/renpy7_native/prepare_twin7.sh"]' \
#       ./prepare-games.sh --yes "<game folder>"
# BUILD_CPYTHON: the build tree (default: ../build-cpython next to the repo).
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
B=${BUILD_CPYTHON:-$(cd "$REPO/../build-cpython" && pwd)}
while [ $# -gt 1 ]; do
    case $1 in
        --game) TWIN_GAME=$2 ;;
        --out) TWIN_PREPARE_OUT=$2 ;;
        --work) TWIN_PREPARE_WORK=$2 ;;
    esac
    shift 2
done
export TWIN_GAME TWIN_PREPARE_OUT TWIN_PREPARE_WORK
PYTHONHOME=$B/r7/host-python2 exec "$B/r7/host-twin/python2-renpy7" -S -B \
    "$REPO/tests/device/renpy7_native/run_host_twin7.py" "$B/r7" prepare
