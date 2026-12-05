# Host build step, never shipped: make upstream Ren'Py compile every
# renpy/common script module (.rpym -> .rpymc) without running any of them.
#
# Ren'Py compiles a module only when a game loads it, and writes the .rpymc
# next to the source. On the Vita, renpy/common lives on read-only app0:, so
# tools/stage_engine_data.py ships the compiled form; this game produces it
# with upstream's own Script.load_file (parse, name, write; nothing is
# registered or executed). Run by: run_host_twin.py <site> compile_modules

init -1500 python early:
    _vita_compiled = []
    for _fn, _dir in sorted(renpy.game.script.module_files):
        if _dir and "/renpy/common" in _dir.replace("\\", "/"):
            # Script.load_file parses, names and writes the .rpymc; it does
            # not register or run the statements (load_module would).
            renpy.game.script.load_file(_dir, _fn + ".rpym")
            _vita_compiled.append(_fn)
    renpy.display.log.write("COMPILE-MODULES: %d modules compiled" % len(_vita_compiled))

label start:
    $ renpy.quit()
