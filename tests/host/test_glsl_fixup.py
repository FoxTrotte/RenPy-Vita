"""Host test of the GLSL rewrite the GL bridge applies before VitaGL
(renderer/vitagl/glsl_fixup.c, TEST_REPORT 7di).

VitaGL's GLSL->Cg translation maps only the .s/.t swizzle letters; .p/.q
fail in the console's compiler. glsl_fixup_source() rewrites every .stpq
swizzle as .xyzw. The C file is compiled with the host compiler and driven
through a small stdin/stdout program; the test skips without a C compiler.
The cases use synthetic shaders shaped like the ones that failed (a
nine-slice frame on vec4 .s/.t/.p/.q and a bvec3 .p), not game code.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include "renderer/vitagl/glsl_fixup.h"

int main(void)
{
    static char buf[1 << 16];
    size_t n = fread(buf, 1, sizeof(buf), stdin);
    unsigned count = 99;
    char *out = glsl_fixup_source(buf, n, &count);
    if (out == NULL) {
        printf("UNCHANGED %u\n", count);
        return 0;
    }
    printf("CHANGED %u\n", count);
    fputs(out, stdout);
    free(out);
    return 0;
}
"""


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class GlslFixupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="glsl_fixup_")
        driver = os.path.join(cls.tmp, "driver.c")
        with open(driver, "w") as f:
            f.write(DRIVER)
        cls.exe = os.path.join(cls.tmp, "driver")
        subprocess.run(
            ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", ROOT, driver,
             os.path.join(ROOT, "renderer", "vitagl", "glsl_fixup.c"), "-o", cls.exe],
            check=True, capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def fix(self, src):
        out = subprocess.run([self.exe], input=src, capture_output=True, text=True, timeout=30, check=True).stdout
        head, _, body = out.partition("\n")
        word, count = head.split()
        return (body if word == "CHANGED" else None), int(count)

    def test_nine_slice_frame(self):
        src = ("vec4 border = u_border + .5;\nvec2 uv = vec2(0);\n"
               "if (tl.x < border.s) { uv.s = tl.x; } else if (br.x < border.p) { uv.s = res0.x - br.x; }\n"
               "uv.t = mix(border.t, res0.y - border.q, (tl.y - border.t) / (u_model_size.y - border.t - border.q));\n")
        out, n = self.fix(src)
        self.assertEqual(n, 10)
        self.assertEqual(out, (
            "vec4 border = u_border + .5;\nvec2 uv = vec2(0);\n"
            "if (tl.x < border.x) { uv.x = tl.x; } else if (br.x < border.z) { uv.x = res0.x - br.x; }\n"
            "uv.y = mix(border.y, res0.y - border.w, (tl.y - border.y) / (u_model_size.y - border.y - border.w));\n"))

    def test_bvec_and_multi_letter_swizzles(self):
        out, n = self.fix("float x = u_mode.p ? a : b; vec4 c = t.stpq + t.qp + arr[1].pq + f(a).st;")
        self.assertEqual(n, 5)
        self.assertEqual(out, "float x = u_mode.z ? a : b; vec4 c = t.xyzw + t.wz + arr[1].zw + f(a).xy;")

    def test_numbers_members_and_other_sets_untouched(self):
        src = ("float a = 1.5 * 2.e1 + 3.;\nvec2 p = v.xy + c.rgba.xy;\n"
               "float s = 1., t = 2.; float q = obj.size + obj.s2 + v.stpqs.x;\n")
        out, n = self.fix(src)
        self.assertIsNone(out)
        self.assertEqual(n, 0)

    def test_struct_left_alone(self):
        out, n = self.fix("struct L { float p; };\nuniform L l;\nfloat a = l.p + v.q;\n")
        self.assertIsNone(out)
        self.assertEqual(n, 0)

    def test_engine_style_shader_unchanged(self):
        src = ("uniform sampler2D tex0;\nvarying vec2 v_tex_coord;\nvoid main() {\n"
               "    gl_FragColor = texture2D(tex0, v_tex_coord.xy, u_lod_bias);\n"
               "    gl_FragColor = gl_FragColor * u_renpy_alpha;\n}\n")
        out, n = self.fix(src)
        self.assertIsNone(out)


if __name__ == "__main__":
    unittest.main()
