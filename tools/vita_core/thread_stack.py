"""Heuristic backtrace for any thread in a Vita core dump (.psp2dmp).

Runs on top of xyzz/vita-parse-core (github.com/xyzz/vita-parse-core, not
vendored; it is Python 2 code: on Python 3 its util.c_str/hexdump and the
elftools py3compat import need porting, see TEST_REPORT 7ag). Put this file
next to its core.py/util.py and run it with pyelftools installed.
Used for TEST_REPORT 7an (main thread blocked in HarfBuzz).

usage: thread_stack.py <core> <elf> <thread-name-or-uid> [words]

Prints the thread's registers, then every stack word that points into the
main module's text segment, with the containing ELF function (from nm).
ELF address = 0x81000000 + module offset (segment 1).
"""
import bisect
import subprocess
import sys

from core import CoreParser
from util import u32

core_path, elf_path, which = sys.argv[1], sys.argv[2], sys.argv[3]
words = int(sys.argv[4]) if len(sys.argv) > 4 else 4096

syms = []
for line in subprocess.run(["arm-vita-eabi-nm", "-n", "--defined-only", elf_path],
                           capture_output=True, text=True).stdout.splitlines():
    parts = line.split()
    if len(parts) == 3 and parts[1].lower() in ("t", "w"):
        syms.append((int(parts[0], 16), parts[2]))
addrs = [a for a, _ in syms]


def func_of(elf_addr):
    i = bisect.bisect_right(addrs, elf_addr) - 1
    if i < 0:
        return "?"
    return "%s+0x%x" % (syms[i][1], elf_addr - syms[i][0])


core = CoreParser(core_path)
thread = None
for t in core.threads:
    if t.name == which or "0x%x" % t.uid == which:
        thread = t
if thread is None:
    sys.exit("no thread %r" % which)


def describe(v):
    note = core.get_address_notation("x", v)
    if note.is_located() and note._VitaAddress__module.name.startswith("RenPyVita") and note._VitaAddress__segment.num == 1:
        elf = 0x81000000 + note._VitaAddress__offset
        return "RenPyVita %s (elf 0x%08x)" % (func_of(elf & ~1), elf)
    if note.is_located():
        return "%s@%d + 0x%x" % (note._VitaAddress__module.name, note._VitaAddress__segment.num, note._VitaAddress__offset)
    return None


print("thread %s uid 0x%x status %d" % (thread.name, thread.uid, thread.status))
for i, r in enumerate(thread.regs.gpr[:16]):
    d = describe(r)
    print("  R%-2d 0x%08x %s" % (i, r, d or ""))
sp = thread.regs.gpr[13]
print("stack scan from SP 0x%08x, %d words:" % (sp, words))
for k in range(words):
    addr = sp + 4 * k
    data = core.read_vaddr(addr, 4)
    if not data:
        print("  (unmapped at 0x%08x)" % addr)
        break
    v = u32(data, 0)
    d = describe(v)
    if d and d.startswith("RenPyVita"):
        print("  [sp+0x%04x] 0x%08x %s" % (4 * k, v, d))
    elif d and k < 64:
        print("  [sp+0x%04x] 0x%08x %s" % (4 * k, v, d))
