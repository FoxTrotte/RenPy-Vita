#!/usr/bin/env python3
"""Build the Corresponding Source archive for a RenPy-Vita release (D-075).

RenPy-Vita is GPL-3.0-or-later, so every binary release (the VPK) comes with
the complete source needed to rebuild it:

- this repository at the release tag (our code, our patches to upstream
  projects, and the build scripts in tests/device/);
- the exact upstream sources the build uses, from the persistent build
  directory (build-cpython/, see docs/CPYTHON_VITA_PROBE.md): release
  tarballs as downloaded, and git trees exported at their pinned commits
  (never their working copies, which carry our patches applied);
- for each VitaSDK (vdpm) package linked into the app, the vitasdk/packages
  recipe at the commit that matches the installed version and release, and
  the sources that recipe names, checked against the recipe's sha256sums.

Usage:
    python3 tools/make_source_bundle.py --tag v0.1.0 --out DIR

The result is DIR/RenPy-Vita-<version>-source.tar (uncompressed: almost all
of its members are compressed archives already), with README.txt and
SHA256SUMS inside. Downloads go to a separate cache directory (--work) and
are only hashed and copied, never unpacked or run.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Release tarballs in the build directory: (path, expected sha256 or None).
# The expected values are the ones recorded in THIRD_PARTY_NOTICES.md or the
# build scripts; the others are hashed into SHA256SUMS as found.
BUILD_TARBALLS = [
    ("Python-3.12.8.tgz", None),
    ("r7/Python-2.7.18.tgz", None),
    ("deps/ffmpeg-9.0.2.tar.xz",
     "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e"),
    ("deps/x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.bz2", None),
    ("deps/harfbuzz-14.5.0.tar.xz", None),
    ("deps/fribidi-1.0.16.tar.xz", None),
    ("deps/libwebp-1.6.0.tar.gz", None),
    ("r7/Cython-0.29.32.tar.gz", None),
    ("r7/py2pkgs/ecdsa-0.18.0.tar.gz", None),
    ("r7/py2pkgs/future-0.18.3.tar.gz", None),
    ("r7/py2pkgs/pyasn1-0.4.2.tar.gz", None),
    ("r7/py2pkgs/rsa-3.4.2.tar.gz", None),
    ("r7/py2pkgs/six-1.12.0.tar.gz", None),
    ("r7/py2pkgs/typing-3.10.0.0.tar.gz", None),
    ("wheels/ecdsa-0.19.1-py2.py3-none-any.whl", None),
    ("wheels/six-1.17.0-py2.py3-none-any.whl", None),
]

# Git trees in the build directory, exported at the pinned commit:
# (path, commit, archive name).
BUILD_GIT_TREES = [
    ("renpy-src", "39895c1e017f0b36ffea2447d97eccd69d76ee1c",
     "renpy-8.5.3.26051504"),
    ("r7/renpy-src", "b38cc6a5018edc7da3f201c33f46de666a64f3cd",
     "renpy-8.3.7.25031702"),
    ("r7/pygame_sdl2-src", "7e61ebdbf1fbc2cbff4994dd5c9bdd23411d8d37",
     "pygame_sdl2-renpy-8.3.7.25031702"),
    ("deps/vitagl-src", "e119b3ec158067725659a25b650ebb8f537d1e8f",
     "vitaGL-e119b3ec"),
]

# vdpm packages linked into eboot.bin / renpy7.bin (CMakeLists.txt,
# RENPYVITA_ENGINE_LIBS). Versions come from the installed package database.
VDPM_PACKAGES = [
    "sdl2", "sdl2_image", "freetype", "libpng", "libjpeg-turbo", "libogg",
    "libvorbis", "opus", "flac", "bzip2", "xz", "zlib", "libzip",
    "libmathneon", "vitaShaRK", "SceShaccCgExt",
]

PACKAGES_REPO = "https://github.com/vitasdk/packages"


def log(msg):
    print(msg, flush=True)


def run(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, **kw).stdout


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_archive(repo, commit, prefix, dest):
    """Write `git archive` of commit as a .tar.gz with a fixed mtime."""
    data = run(["git", "-C", repo, "archive", "--format=tar.gz",
                "--prefix=%s/" % prefix, commit])
    with open(dest, "wb") as f:
        f.write(data)


def installed_vdpm_versions(vitasdk):
    local = os.path.join(vitasdk, "var/lib/pacman/local")
    found = {}
    for entry in os.listdir(local):
        m = re.match(r"^(.+)-([^-]+)-([^-]+)$", entry)
        if m:
            found[m.group(1)] = (m.group(2), m.group(3))
    return found


def parse_vitabuild(text):
    """Read pkgname/pkgver/pkgrel, source and sha256sums from a VITABUILD.

    Parsed as text, never sourced: a recipe is shell code from another
    repository. Supports the forms the recipes above use.
    """
    def scalar(name):
        m = re.search(r"^%s=(.*)$" % name, text, re.M)
        return m.group(1).strip().strip("'\"") if m else None

    def array(name):
        m = re.search(r"^%s=\((.*?)\)" % name, text, re.M | re.S)
        if not m:
            return []
        return re.findall(r"""["']([^"']*)["']""", m.group(1))

    v = {"pkgname": scalar("pkgname"), "pkgver": scalar("pkgver"),
         "pkgrel": scalar("pkgrel")}

    def expand(s):
        for key in ("pkgname", "pkgver"):
            s = s.replace("${%s}" % key, v[key]).replace("$%s" % key, v[key])
        if "$" in s:
            raise ValueError("unexpanded variable in %r" % s)
        return s

    v["source"] = [expand(s) for s in array("source")]
    v["sha256sums"] = array("sha256sums")
    return v


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "source-bundle"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest + ".part", "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(dest + ".part", dest)


def vdpm_sources(vitasdk, work, out_dir, readme):
    installed = installed_vdpm_versions(vitasdk)
    clone = os.path.join(work, "vitasdk-packages")
    if not os.path.isdir(os.path.join(clone, ".git")):
        log("cloning %s" % PACKAGES_REPO)
        run(["git", "clone", "-q", PACKAGES_REPO, clone])
    else:
        run(["git", "-C", clone, "fetch", "-q", "origin"])
        run(["git", "-C", clone, "checkout", "-q", "--detach", "origin/HEAD"])
    downloads = os.path.join(work, "downloads")
    os.makedirs(downloads, exist_ok=True)
    readme.append("\nvitasdk/ - VitaSDK packages linked into the app\n")
    readme.append("  Each package's recipe (from %s, at the commit whose\n"
                  "  VITABUILD has the installed version and release) and the\n"
                  "  sources it names. Downloaded sources were checked against\n"
                  "  the recipe's sha256sums.\n" % PACKAGES_REPO)
    for pkg in VDPM_PACKAGES:
        if pkg not in installed:
            raise SystemExit("vdpm package %s is not installed" % pkg)
        ver, rel = installed[pkg]
        commit = None
        for c in run(["git", "-C", clone, "log", "--format=%H", "--",
                      "%s/VITABUILD" % pkg]).decode().split():
            try:
                text = run(["git", "-C", clone, "show",
                            "%s:%s/VITABUILD" % (c, pkg)]).decode()
            except subprocess.CalledProcessError:
                continue
            meta = parse_vitabuild(text)
            if meta["pkgver"] == ver and meta["pkgrel"] == rel:
                commit = c
                break
        if commit is None:
            raise SystemExit("no recipe commit for %s %s-%s" % (pkg, ver, rel))
        pkg_dir = os.path.join(out_dir, "vitasdk", "%s-%s-%s" % (pkg, ver, rel))
        os.makedirs(pkg_dir)
        recipe = os.path.join(pkg_dir, "recipe-%s.tar.gz" % commit[:12])
        data = run(["git", "-C", clone, "archive", "--format=tar.gz",
                    "--prefix=%s/" % pkg, commit, pkg])
        with open(recipe, "wb") as f:
            f.write(data)
        notes = []
        sums = meta["sha256sums"]
        for i, src in enumerate(meta["source"]):
            name, _, url = src.rpartition("::")
            url = url or src
            if not re.match(r"^(git\+)?https?://", url):
                notes.append("%s (in the recipe)" % url)
                continue
            if url.startswith("git+"):
                url, _, ref = url[4:].partition("#")
                kind, _, value = ref.partition("=")
                repo_name = name or os.path.basename(url).removesuffix(".git")
                gdir = os.path.join(work, "git", repo_name)
                if not os.path.isdir(os.path.join(gdir, ".git")):
                    run(["git", "clone", "-q", url, gdir])
                rev = {"tag": "refs/tags/%s" % value,
                       "commit": value}.get(kind)
                if rev is None:
                    raise SystemExit("%s: unsupported git ref %r" % (pkg, ref))
                sha = run(["git", "-C", gdir, "rev-parse",
                           rev + "^{commit}"]).decode().strip()
                dest = os.path.join(pkg_dir, "%s-%s.tar.gz" % (repo_name, sha[:12]))
                git_archive(gdir, sha, "%s-%s" % (repo_name, value), dest)
                notes.append("%s at %s (%s)" % (url, value, sha))
                continue
            fname = name or url.rsplit("/", 1)[-1]
            cached = os.path.join(downloads, "%s-%s" % (pkg, fname))
            if not os.path.exists(cached):
                log("downloading %s" % url)
                download(url, cached)
            want = sums[i] if i < len(sums) else "SKIP"
            got = sha256_file(cached)
            if want != "SKIP" and got != want:
                os.remove(cached)
                raise SystemExit("%s: sha256 mismatch for %s" % (pkg, url))
            shutil.copy(cached, os.path.join(pkg_dir, fname))
            notes.append("%s (sha256 %s)" % (url, "checked" if want != "SKIP" else "not given by the recipe"))
        readme.append("  %s %s-%s: recipe at %s\n" % (pkg, ver, rel, commit))
        for n in notes:
            readme.append("      %s\n" % n)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tag", required=True, help="release tag, e.g. v0.1.0")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--build-dir", default=os.path.join(os.path.dirname(REPO), "build-cpython"))
    ap.add_argument("--work", help="download/clone cache (default OUT/.work)")
    ap.add_argument("--vitasdk", default=os.environ.get("VITASDK", "/usr/local/vitasdk"))
    a = ap.parse_args()

    version = a.tag.lstrip("v")
    name = "RenPy-Vita-%s-source" % version
    work = a.work or os.path.join(a.out, ".work")
    stage = os.path.join(a.out, name)
    if os.path.exists(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)
    os.makedirs(work, exist_ok=True)

    tag_commit = run(["git", "-C", REPO, "rev-parse", a.tag + "^{commit}"]).decode().strip()
    readme = [
        "RenPy-Vita %s - complete source code\n" % version,
        "=" * 40 + "\n\n",
        "The source of RenPy-Vita's binary release %s (RenPyVita.vpk),\n" % a.tag,
        "offered under the GNU GPL, version 3 or later. Build steps:\n",
        "README.md, docs/CPYTHON_VITA_PROBE.md, docs/NATIVE_BUILD.md and\n",
        "docs/RENPY7_PLAN.md in the RenPy-Vita archive.\n\n",
        "RenPy-Vita-%s.tar.gz - this project at tag %s (%s),\n" % (version, a.tag, tag_commit),
        "  with its patches to the upstream projects (third_party/patches,\n",
        "  runtime/renpy/*patches*, tests/device/renpy_native/vitagl_patches)\n",
        "  and the scripts that build them (tests/device).\n",
        "\nupstream/ - sources built by the scripts in tests/device\n",
    ]

    log("archiving %s (%s)" % (a.tag, tag_commit))
    git_archive(REPO, tag_commit, "RenPy-Vita-%s" % version,
                os.path.join(stage, "RenPy-Vita-%s.tar.gz" % version))

    up = os.path.join(stage, "upstream")
    os.makedirs(up)
    for rel, want in BUILD_TARBALLS:
        src = os.path.join(a.build_dir, rel)
        got = sha256_file(src)
        if want and got != want:
            raise SystemExit("sha256 mismatch: %s" % src)
        shutil.copy(src, up)
        readme.append("  %s: release download as built\n" % os.path.basename(rel))
    for rel, commit, arch_name in BUILD_GIT_TREES:
        src = os.path.join(a.build_dir, rel)
        run(["git", "-C", src, "cat-file", "-e", commit + "^{commit}"])
        git_archive(src, commit, arch_name, os.path.join(up, arch_name + ".tar.gz"))
        readme.append("  %s.tar.gz: git commit %s, unmodified\n" % (arch_name, commit))

    vdpm_sources(a.vitasdk, work, stage, readme)

    readme.append(
        "\nNot included: the VitaSDK toolchain itself (https://vitasdk.org/,\n"
        "version in docs/UPSTREAM_BASELINE.md) and libshacccg.suprx, which\n"
        "is part of the Vita's firmware and never distributed.\n")
    with open(os.path.join(stage, "README.txt"), "w") as f:
        f.writelines(readme)

    sums = []
    for root, _dirs, files in os.walk(stage):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            sums.append("%s  %s\n" % (sha256_file(p), os.path.relpath(p, stage)))
    with open(os.path.join(stage, "SHA256SUMS"), "w") as f:
        f.writelines(sorted(sums, key=lambda s: s[66:]))

    tar_path = os.path.join(a.out, name + ".tar")
    with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as t:
        t.add(stage, arcname=name, filter=lambda ti: _normalise(ti))
    log("wrote %s (%d bytes)" % (tar_path, os.path.getsize(tar_path)))
    log("sha256 %s" % sha256_file(tar_path))


def _normalise(ti):
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = ""
    ti.mode = 0o755 if ti.isdir() else 0o644
    return ti


if __name__ == "__main__":
    sys.exit(main())
