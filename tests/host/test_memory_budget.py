"""Host test for app/memory_budget.c: Ren'Py's image cache sized from the GPU
memory free at game start (D-062, TEST_REPORT 7cd)."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIB = 1024 * 1024


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class TestImageCacheBudget(unittest.TestCase):
    def budget(self, vram_mib, ram_mib):
        tmp = tempfile.mkdtemp()
        try:
            src = os.path.join(tmp, "h.c")
            exe = os.path.join(tmp, "h")
            with open(src, "w") as f:
                f.write('#include <stdio.h>\n#include "app/memory_budget.h"\n'
                        "int main(void) { printf(\"%%d\", image_cache_budget_mb(%dull, %dull)); return 0; }\n"
                        % (int(vram_mib * MIB), int(ram_mib * MIB)))
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-I", str(ROOT), src,
                            str(ROOT / "app" / "memory_budget.c"), "-o", exe], check=True)
            return int(subprocess.run([exe], capture_output=True, text=True, check=True).stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_device_numbers(self):
        # WaniGame's start on the device (TEST_REPORT 7cd): vram 79.2, ram 31.5 MiB free.
        self.assertEqual(self.budget(79.2, 31.5), 62)

    def test_clamped(self):
        self.assertEqual(self.budget(10, 5), 32)
        self.assertEqual(self.budget(200, 100), 80)


if __name__ == "__main__":
    unittest.main()
