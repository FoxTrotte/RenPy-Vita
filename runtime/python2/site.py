# Copyright 2013-2020 Tom Rothamel <pytom@bishoujo.us>
#
# Permission is hereby granted, free of charge, to any person
# obtaining a copy of this software and associated documentation files
# (the "Software"), to deal in the Software without restriction,
# including without limitation the rights to use, copy, modify, merge,
# publish, distribute, sublicense, and/or sell copies of the Software,
# and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
#
# The above copyright notice and this permission notice shall be
# included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
# NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
# LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
# OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
# WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

# RenPy-Vita: the `site` module of renpy7.bin's Python 2 (D-068, R7-2).
#
# Upstream's static Python 2 builds replace the stdlib site.py with
# renpy-build's runtime/site2.py (tag renpy-8.3.7.25031702); this is that
# file, cut to what applies to the Vita. Kept, unchanged: the UTF-8 default
# encoding, the importer for built-in submodules, and the queue alias.
# Removed: the sys.executable / Ren'Py executable search and the sys.path
# layout (renpy7.bin sets sys.path in pyhost2.c), and the Android and iOS
# start-up. tools/pack_python27_zip.py ships it as site.pyc in place of the
# stdlib's; pyhost2.c imports it once sys.path is set. The stdlib site.py
# must not run: its abs__file__() touches every loaded module's __file__,
# and pygame_sdl2's stand-ins for modules a static build leaves out (font,
# mixer) raise NotImplementedError there.

import sys
import locale

# Set the default encoding to utf-8.
sys.setdefaultencoding("utf-8")


def getpreferredencoding(do_setlocale=True):
    return "utf-8"


locale.getpreferredencoding = getpreferredencoding

# Submodule importing ##########################################################

# Allow Python to import submodules. Python 2 looks up built-in (statically
# linked) modules only at the top level; renpy7.bin's inittab holds
# renpy.display.render and the like under their full names.
import imp


class BuiltinSubmoduleImporter(object):

    def find_module(self, name, path=None):
        if path is None:
            return None

        if "." not in name:
            return None

        if name in sys.builtin_module_names:
            return self

        return None

    def load_module(self, name):
        f, pathname, desc = imp.find_module(name, None)
        return imp.load_module(name, f, pathname, desc)


sys.meta_path.append(BuiltinSubmoduleImporter())

# Alias queue to queue. ########################################################

import Queue
sys.modules["queue"] = Queue
