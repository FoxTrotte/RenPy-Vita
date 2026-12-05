# RenPy-Vita shader fixture (TEST_REPORT 7di). Synthetic; contains no game
# content.
#
# 1. "fixture.pq" reads a vec4 uniform through the .s/.t/.p/.q swizzles, as
#    a nine-slice frame shader does. VitaGL's GLSL->Cg translation has no
#    .p/.q, so before the bridge's glsl_fixup the console's compiler rejected
#    it, and VitaGL then crashed in glLinkProgram. Expected picture (20 s, so
#    a window capture every 10 s sees it; shader-pq.png in the save folder on
#    the PC, where Ren'Py's screenshot works): an 800x400 box, its top-left
#    600x200 green, the rest blue. The parts are fragment_300, after
#    renpy.texture (fragment_200) has drawn the Solid. The log has
#    "SHADER-TEST: pq shown" and the bridge's "rewritten as .xyzw" line.
# 2. "fixture.broken" does not compile anywhere (an undefined name). Expected:
#    no crash; "Shader Compiler: E]" and "did not link" lines in the app log,
#    Ren'Py's "Error linking shader fixture.broken" and its exception screen.

define config.screen_width = 1280
define config.screen_height = 720
define config.save_directory = "RenPyVitaShaderFixture"

init python:
    def shader_mark(what):
        renpy.display.log.write("SHADER-TEST: %s" % (what,))

    renpy.register_shader("fixture.pq", variables="""
        uniform vec4 u_split;
        attribute vec2 a_tex_coord;
        varying vec2 v_tex_coord;
    """, vertex_200="""
        v_tex_coord = a_tex_coord;
    """, fragment_300="""
        vec2 uv = vec2(0);
        uv.s = v_tex_coord.x;
        uv.t = v_tex_coord.y;
        if (uv.s < u_split.p && uv.t < u_split.q) {
            gl_FragColor = vec4(0., 1., 0., 1.);
        } else {
            gl_FragColor = vec4(0., 0., u_split.s + u_split.t, 1.);
        }
    """)

    renpy.register_shader("fixture.broken", variables="""
        attribute vec2 a_tex_coord;
        varying vec2 v_tex_coord;
    """, vertex_200="""
        v_tex_coord = a_tex_coord;
    """, fragment_300="""
        gl_FragColor = vec4(no_such_name, 0., 0., 1.);
    """)

transform pq_box:
    mesh True
    shader "fixture.pq"
    u_split (0.5, 0.5, 0.75, 0.5)
    align (0.5, 0.5)

transform broken_box:
    mesh True
    shader "fixture.broken"
    align (0.5, 0.5)

label start:
    scene black
    show expression Solid("#fff", xysize=(800, 400)) at pq_box as box
    pause 2.0
    python:
        import os as _shader_os
        _shader_path = _shader_os.path.join(config.savedir, "shader-pq.png")
        renpy.screenshot(_shader_path)
        shader_mark("pq shown; screenshot %s" % _shader_path)
    pause 18.0
    $ shader_mark("broken next")
    show expression Solid("#fff", xysize=(800, 400)) at broken_box as box2
    pause 6.0
    $ shader_mark("broken shown without an error (unexpected)")
    $ renpy.quit()
