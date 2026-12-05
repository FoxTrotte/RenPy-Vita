# -*- coding: utf-8 -*-
# RenPy-Vita: self-test of the Python 2.7.18 runtime in renpy7.bin (D-068,
# docs/RENPY7_PLAN.md R7-1, device run A). Executed as data by
# runtime/python2/pyhost2.c, not importable; every line goes to the log
# through _renpyvita.log, and RESULT says whether every check passed.
#
# What Ren'Py 7 needs from the interpreter before any engine code runs:
# the stdlib and the Python 2 packages upstream ships, threads with real
# stacks, timed waits that wait, a GIL other threads get, large
# allocations, and UTF-8 file names.
from __future__ import print_function

import sys
import time

import _renpyvita

log = _renpyvita.log
results = []


def check(name, fn):
    t0 = time.time()
    try:
        detail = fn()
        ok = True
    except Exception as exc:  # reported, then the next check runs
        detail = "%s: %s" % (type(exc).__name__, exc)
        ok = False
    log("selftest: %s %s (%.0f ms)%s" % ("PASS" if ok else "FAIL", name, (time.time() - t0) * 1000.0,
                                         ": %s" % detail if detail else ""))
    results.append(ok)


def interpreter():
    import os
    # sys.argv must exist (the launcher and Ren'Py read it): device run B
    # stopped without it (TEST_REPORT 7cp). [''] as in an embedded Python 3.
    assert getattr(sys, "argv", None) == [""], getattr(sys, "argv", "missing")
    return "%s, platform %s, maxunicode %d, file system encoding %s, path %s, argv %r, executable %r, cwd %r" % (
        sys.version.split()[0], sys.platform, sys.maxunicode, sys.getfilesystemencoding(), sys.path, sys.argv,
        sys.executable, os.getcwd())


def main_thread_recursion():
    """Python 2 recurses on the C stack for every Python call; the main
    thread runs Ren'Py with Python's default recursion limit (1000), so
    it must hold nearly that many nested calls (renpy7.bin asks for a
    4 MiB main stack)."""
    import threading
    assert threading.current_thread().name == "MainThread"
    depth = sys.getrecursionlimit() - 50

    def deep(k):
        return 0 if k == 0 else 1 + deep(k - 1)

    assert deep(depth) == depth
    return "%d nested calls on the main thread (limit %d)" % (depth, sys.getrecursionlimit())


def stdlib():
    names = ("os re json zlib hashlib binascii cPickle pickle datetime unicodedata struct io codecs collections "
             "functools itertools random math threading Queue subprocess select encodings.utf_8 zipfile weakref "
             "copy string textwrap locale heapq bisect cStringIO array operator").split()
    for n in names:
        __import__(n)
    return "%d modules" % len(names)


def renpy7_packages():
    import future.utils
    import future.standard_library  # noqa: F401
    import builtins  # noqa: F401  (python-future's)
    import six
    import typing  # noqa: F401
    import ecdsa
    import rsa  # noqa: F401
    import pyasn1  # noqa: F401
    assert future.utils.PY2
    return "future PY2=%s, six %s, ecdsa %s" % (future.utils.PY2, six.__version__, ecdsa.__version__)


def hashes():
    import hashlib
    want = {
        "md5": "900150983cd24fb0d6963f7d28e17f72",
        "sha1": "a9993e364706816aba3e25717850c26c9cd0d89d",
        "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        "sha512": "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a2192992a274fc1a836ba3c23a3feebbd"
                  "454d4423643ce80e2a9ac94fa54ca49f",
    }
    for name, digest in want.items():
        got = hashlib.new(name, b"abc").hexdigest()
        assert got == digest, (name, got)
    return "md5 sha1 sha256 sha512 match"


def zlib_round_trip():
    import zlib
    data = b"".join(bytes(bytearray(((i * 7) + (i >> 8)) & 255 for i in range(4096))) for _ in range(256))
    packed = zlib.compress(data, 6)
    assert zlib.decompress(packed) == data
    return "1 MiB -> %d bytes and back" % len(packed)


def big_allocation():
    # Two buffers built separately and compared byte for byte (an aggregate
    # of an unwritten buffer can pass by chance, D-028).
    n = 8 * 1024 * 1024
    a = bytearray(n)
    for off in range(0, n, 65536):
        a[off:off + 65536] = bytearray(range(256)) * 256
    b = bytearray(bytes(bytearray(range(256))) * (n // 256))
    assert len(a) == n and a == b
    assert a[123457] == 123457 % 256
    return "8 MiB written and compared"


def threads_with_stacks():
    import threading
    out = []

    def deep(k):
        return 0 if k == 0 else 1 + deep(k - 1)

    def worker(i):
        out.append((i, deep(400)))

    ts = [threading.Thread(target=worker, args=(i,), name="selftest-%d" % i) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10.0)
    assert not any(t.is_alive() for t in ts), "a thread did not finish"
    assert sorted(out) == [(i, 400) for i in range(4)], out
    return "4 threads, 400 frames deep each"


def lock_contention():
    import threading
    lock = threading.Lock()
    box = [0]

    def add():
        for _ in range(20000):
            with lock:
                box[0] += 1

    ts = [threading.Thread(target=add) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20.0)
    assert box[0] == 40000, box[0]
    return "40000 increments under a lock"


def sleep_timing():
    t0 = time.time()
    time.sleep(0.1)
    dt = time.time() - t0
    assert 0.08 <= dt <= 0.5, dt
    return "time.sleep(0.1) took %.3f s" % dt


def condition_timeout():
    import threading
    c = threading.Condition()
    with c:
        t0 = time.time()
        c.wait(0.2)
        dt = time.time() - t0
    assert 0.15 <= dt <= 1.0, dt
    return "Condition.wait(0.2) returned after %.3f s" % dt


def event_across_threads():
    import threading
    e = threading.Event()

    def setter():
        time.sleep(0.1)
        e.set()

    threading.Thread(target=setter).start()
    t0 = time.time()
    got = e.wait(2.0)
    dt = time.time() - t0
    assert got and dt < 1.5, (got, dt)
    return "set by another thread after %.3f s" % dt


def ticks_while_another_computes(main_waits):
    """A thread that sleeps 5 ms at a time counts how often it gets the GIL
    while another thread computes for 0.3 s. Python 2's stock hand-off
    (release, retake at once) starved it on the device: 1 tick (TEST_REPORT
    7cm). The fair hand-off (cpython-2.7.18-vita-fairgil.patch) switches
    after 5 ms, so expect about 26; the PC without the patch, with the
    Vita's scheduling imitated, got 7."""
    import threading
    ticks = [0]
    stop = threading.Event()

    def tick():
        while not stop.is_set():
            ticks[0] += 1
            time.sleep(0.005)

    def compute():
        t0 = time.time()
        x = 0
        while time.time() - t0 < 0.3:
            x += 1

    t = threading.Thread(target=compute if main_waits else tick)
    t.start()
    if main_waits:
        t0 = time.time()
        while time.time() - t0 < 0.3:
            ticks[0] += 1
            time.sleep(0.005)
    else:
        compute()
    stop.set()
    t.join(2.0)
    assert not t.is_alive(), "the other thread did not finish"
    assert ticks[0] >= 15, ticks[0]
    return ticks[0]


def gil_hand_off():
    return "background thread ran %d times while the main thread computed for 0.3 s" % (
        ticks_while_another_computes(False))


def gil_hand_back():
    return "main thread ran %d times while a background thread computed for 0.3 s" % (
        ticks_while_another_computes(True))


def native_layer():
    """R7-2: the Ren'Py 7 native modules linked into renpy7.bin are all
    registered as built-ins, the site module (runtime/python2/site.py) did
    its work, and modules that need only the stdlib import through the
    built-in submodule importer, under a stand-in for their package (the
    Python packages ship in R7-3)."""
    import imp
    count = getattr(_renpyvita, "native_module_count", None)
    if count is None:
        return "no native layer in this interpreter"
    names = [n for n in sys.builtin_module_names
             if n.startswith(("renpy.", "pygame_sdl2.")) or n in ("_renpy", "_renpybidi")]
    assert len(names) == count > 0, (len(names), count)
    assert sys.getdefaultencoding() == "utf-8", sys.getdefaultencoding()
    assert any(type(i).__name__ == "BuiltinSubmoduleImporter" for i in sys.meta_path), sys.meta_path
    import Queue
    import queue
    assert queue is Queue
    # The real package when renpy7.zip is on sys.path (renpy7.bin): its
    # __init__ imports every module. Elsewhere a stand-in, removed after, so
    # nothing here changes what a game started next imports.
    try:
        import pygame_sdl2  # noqa: F401
        stand_in = False
    except ImportError:
        stand_in = True
        for name in [n for n in sys.modules if n == "pygame_sdl2" or n.startswith("pygame_sdl2.")]:
            del sys.modules[name]
        pkg = imp.new_module("pygame_sdl2")
        pkg.__path__ = []
        sys.modules["pygame_sdl2"] = pkg
    imported = []
    try:
        for name in ("_renpybidi", "pygame_sdl2.error", "pygame_sdl2.color", "pygame_sdl2.rect",
                     "pygame_sdl2.locals", "pygame_sdl2.power"):
            __import__(name)
            assert imp.is_builtin(name), name
            imported.append(name)
    finally:
        if stand_in:
            for name in [n for n in sys.modules if n == "pygame_sdl2" or n.startswith("pygame_sdl2.")]:
                del sys.modules[name]
    return "%d built-in modules, utf-8, submodule importer; imported %s%s" % (
        len(names), ", ".join(imported), " (stand-in package)" if stand_in else "")


def unicode_files():
    import os
    d = u"ux0:data/RenPy-Vita/tmp"
    try:
        os.makedirs(d)
    except OSError:
        pass
    name = u"ünïcødé-テスト.txt"
    path = d + u"/" + name
    with open(path, "wb") as f:
        f.write(u"ok é".encode("utf-8"))
    try:
        listed = os.listdir(d)
        assert name in listed, listed
        with open(path, "rb") as f:
            assert f.read().decode("utf-8") == u"ok é"
    finally:
        os.remove(path)
    return "written, listed and read back"


def pickle_unicode():
    import cPickle
    value = {u"clé": [u"テスト", 1, 2.5, None, (u"a", b"b")]}
    for protocol in (0, 2):
        assert cPickle.loads(cPickle.dumps(value, protocol)) == value
    return "protocols 0 and 2"


log("selftest: Python 2 runtime self-test (D-068, R7-1)")
for name, fn in (("interpreter", interpreter), ("main thread recursion", main_thread_recursion),
                 ("stdlib imports", stdlib), ("Ren'Py 7 packages", renpy7_packages),
                 ("hashes", hashes), ("zlib", zlib_round_trip), ("8 MiB allocation", big_allocation),
                 ("threads and stacks", threads_with_stacks), ("lock contention", lock_contention),
                 ("time.sleep", sleep_timing), ("Condition.wait timeout", condition_timeout),
                 ("Event across threads", event_across_threads), ("GIL hand-off", gil_hand_off),
                 ("GIL hand-back", gil_hand_back),
                 ("unicode file names", unicode_files), ("cPickle unicode", pickle_unicode),
                 ("Ren'Py 7 native layer", native_layer)):
    check(name, fn)

RESULT = all(results)
log("selftest: %d of %d checks passed -> %s" % (sum(results), len(results), "PASS" if RESULT else "FAIL"))
