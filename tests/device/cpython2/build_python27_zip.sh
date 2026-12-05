#!/usr/bin/env bash
# Build python27.zip for the Ren'Py 7 runtime (D-068, docs/RENPY7_PLAN.md R7-1):
# the CPython 2.7.18 standard library (patched tree) plus the pure-Python packages
# upstream ships with Ren'Py 7.8.7 (renpy-build tasks/python2.py, tag
# renpy-8.3.7.25031702), compiled to 2.7 bytecode by tools/pack_python27_zip.py.
#
# Packages are fetched as sdists from PyPI and checked against the sha256
# PyPI publishes (pinned below). Not included yet: requests, urllib3, idna,
# certifi, pysocks (network fetches; Ren'Py 7 imports them only on use, and
# the Vita build has no _socket yet), pefile and win_inet_pton (Windows).
#
# Usage:  tests/device/cpython2/build_python27_zip.sh   (after build_cpython2.sh)
# Output: $BASE/r7/python27.zip
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BASE="${CPYTHON_BASE:-$(cd "$(dirname "$0")/../../../.." && pwd)/build-cpython}"
R7="$BASE/r7"
PY2="$R7/host-python2/bin/python2.7"
PKG="$R7/py2pkgs"
mkdir -p "$PKG"

fetch() { # name version sha256 url
    local f="$PKG/$1-$2.tar.gz"
    [ -f "$f" ] || curl -fsSL --retry 3 -o "$f.part" "$4" && { [ -f "$f" ] || mv "$f.part" "$f"; }
    echo "$3  $f" | sha256sum -c - >/dev/null
    [ -d "$PKG/$1-$2" ] || tar -xzf "$f" -C "$PKG"
}
fetch future 0.18.3 34a17436ed1e96697a86f9de3d15a3b0be01d8bc8de9c1dffd59fb8234ed5307 \
    https://files.pythonhosted.org/packages/8f/2e/cf6accf7415237d6faeeebdc7832023c90e0282aa16fd3263db0eb4715ec/future-0.18.3.tar.gz
fetch six 1.12.0 d16a0141ec1a18405cd4ce8b4613101da75da0e9a7aec5bdd4fa804d0e0eba73 \
    https://files.pythonhosted.org/packages/dd/bf/4138e7bfb757de47d1f4b6994648ec67a51efe58fa907c1e11e350cddfca/six-1.12.0.tar.gz
fetch typing 3.10.0.0 13b4ad211f54ddbf93e5901a9967b1e07720c1d1b78d596ac6a439641aa1b130 \
    https://files.pythonhosted.org/packages/b0/1b/835d4431805939d2996f8772aca1d2313a57e8860fec0e48e8e7dfe3a477/typing-3.10.0.0.tar.gz
fetch ecdsa 0.18.0 190348041559e21b22a1d65cee485282ca11a6f81d503fddb84d5017e9ed1e49 \
    https://files.pythonhosted.org/packages/ff/7b/ba6547a76c468a0d22de93e89ae60d9561ec911f59532907e72b0d8bc0f1/ecdsa-0.18.0.tar.gz
fetch rsa 3.4.2 25df4e10c263fb88b5ace923dd84bf9aa7f5019687b5e55382ffcdb8bede9db5 \
    https://files.pythonhosted.org/packages/14/89/adf8b72371e37f3ca69c6cb8ab6319d009c4a24b04a31399e5bd77d9bb57/rsa-3.4.2.tar.gz
fetch pyasn1 0.4.2 d258b0a71994f7770599835249cece1caef3c70def868c4915e6e5ca49b67d15 \
    https://files.pythonhosted.org/packages/eb/3d/b7d0fdf4a882e26674c68c20f40682491377c4db1439870f5b6f862f76ed/pyasn1-0.4.2.tar.gz

# One staging folder per package, holding only its importable top level.
STAGE="$R7/py2stage"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -r "$PKG/future-0.18.3/src/." "$STAGE/"
cp "$PKG/six-1.12.0/six.py" "$STAGE/"
cp "$PKG/typing-3.10.0.0/python2/typing.py" "$STAGE/"   # setup.py: package_dir {2: "python2"}
cp -r "$PKG/ecdsa-0.18.0/src/ecdsa" "$STAGE/"
cp -r "$PKG/rsa-3.4.2/rsa" "$STAGE/"
cp -r "$PKG/pyasn1-0.4.2/pyasn1" "$STAGE/"
# Upstream's Python 2 site for static builds, in place of the stdlib's
# (runtime/python2/site.py, R7-2): a later root overrides the stdlib.
cp "$REPO/runtime/python2/site.py" "$STAGE/site.py"

# The stdlib comes from the patched source tree (Lib/subprocess.py needs the
# Vita patch; the host install predates it).
"$PY2" "$REPO/tools/pack_python27_zip.py" "$R7/python27.zip" "$R7/Python-2.7.18/Lib" "$STAGE"
sha256sum "$R7/python27.zip"
