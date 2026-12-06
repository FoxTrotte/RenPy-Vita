#!/bin/sh
# RenPy-Vita: prepare your Ren'Py games on this computer before playing them
# on the Vita (Linux and macOS; on Windows use prepare-games.bat).
#
#   ./prepare-games.sh                      asks for the game folders
#   ./prepare-games.sh "My Game-1.0-pc" ...  prepares these
#
# Converts the games' movies for the Vita's video chip and does the slow
# first-start work of Ren'Py 7 games, into RenPy-Vita-cache/ (copy what is
# inside it into ux0:data/RenPy-Vita/cache/ on the Vita). The games' own
# files are only read. Python 3 is used from this computer, or downloaded
# once into .renpy-vita-tools/ when there is none; the rest is downloaded by
# tools/prepare_games.py (see there).

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOOLS=${RENPY_VITA_TOOLS_DIR:-"$HERE/.renpy-vita-tools"}

# python-build-standalone (https://github.com/astral-sh/python-build-standalone),
# release 20261201, CPython 3.12.16: "<file> <sha256>".
PBS_URL=https://github.com/astral-sh/python-build-standalone/releases/download/20261201
PBS_LINUX_X86_64="cpython-3.12.16+20261201-x86_64-unknown-linux-gnu-install_only.tar.gz ed82eead6b80ced86c75b6c7ecaa204e2dc4cb5b780eea0475f68414595afe55"
PBS_LINUX_AARCH64="cpython-3.12.16+20261201-aarch64-unknown-linux-gnu-install_only.tar.gz e1ce94941e27f99e4cdbabdfe5e82d05a35b76afbae977b8531d4afcd35b2566"
PBS_MAC_X86_64="cpython-3.12.16+20261201-x86_64-apple-darwin-install_only.tar.gz 5f511089f588c511ed3c26bbbc1de5047dcbead229d2a715160f4dd159c0180e"
PBS_MAC_ARM64="cpython-3.12.16+20261201-aarch64-apple-darwin-install_only.tar.gz 0e261d16dc690890b864c7e4895dd353b2b90d53177822ad3c16c5949e1417c2"

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
    B=$(printf '\033[1m'); C=$(printf '\033[36m'); R=$(printf '\033[31m'); N=$(printf '\033[0m')
else
    B=; C=; R=; N=
fi

say() { printf '%s\n' "$*"; }
die() {
    say ""
    say "  ${R}${B}✘${N} $*"
    say ""
    if [ -t 0 ]; then printf '  Press Enter to close. '; read -r _; fi
    exit 1
}

python_ok() {
    "$1" -c 'import sys, ssl, zlib, tarfile; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
    else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

fetch() {  # url file
    if command -v curl >/dev/null 2>&1; then curl -fL --progress-bar -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then wget -q --show-progress -O "$2" "$1"
    else return 1; fi
}

get_python() {
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64|Linux-amd64) pin=$PBS_LINUX_X86_64 ;;
        Linux-aarch64|Linux-arm64) pin=$PBS_LINUX_AARCH64 ;;
        Darwin-x86_64) pin=$PBS_MAC_X86_64 ;;
        Darwin-arm64) pin=$PBS_MAC_ARM64 ;;
        *) die "Python 3.8 or later is needed: install it with your system's package manager, then run this again." ;;
    esac
    file=${pin% *}
    sha=${pin#* }
    say "  ${B}Python 3 is needed:${N} downloading a private copy into .renpy-vita-tools (about 30-70 MB)..."
    mkdir -p "$TOOLS/downloads" || die "cannot write to $TOOLS"
    fetch "$PBS_URL/$file" "$TOOLS/downloads/$file.part" ||
        die "Could not download Python (is curl or wget installed, and the internet reachable?)."
    got=$(sha256_of "$TOOLS/downloads/$file.part")
    if [ "$got" != "$sha" ]; then
        rm -f "$TOOLS/downloads/$file.part"
        die "The Python download is not the expected file; it was deleted. Try again later."
    fi
    rm -rf "$TOOLS/python.part"
    mkdir -p "$TOOLS/python.part"
    tar -xzf "$TOOLS/downloads/$file.part" -C "$TOOLS/python.part" || die "Could not unpack Python."
    rm -rf "$TOOLS/python"
    mv "$TOOLS/python.part/python" "$TOOLS/python" && rm -rf "$TOOLS/python.part" "$TOOLS/downloads/$file.part"
    PY="$TOOLS/python/bin/python3"
    python_ok "$PY" || die "The downloaded Python does not run on this computer."
}

PY=
for candidate in "$TOOLS/python/bin/python3" python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && python_ok "$candidate"; then
        PY=$candidate
        break
    fi
done
[ -n "$PY" ] || get_python

exec "$PY" "$HERE/tools/prepare_games.py" "$@"
