# RenPy-Vita stand-in for Ren'Py 7's native module _renpytfd (D-068).
#
# runtime/renpy/overlay/renpy/tfd.py for Ren'Py 7: there the module is the
# top-level _renpytfd (module/_renpytfd.pyx in the 7.8.7 tree) instead of
# renpy.tfd, with the same functions. It wraps tinyfiledialogs, the desktop's
# own dialogs, which the Vita does not have, so it is not built
# (build_renpy7_native.sh builds upstream's static list, which leaves it out
# as on Android and iOS). Games that import it on desktop platforms get this.
#
# Every dialog answers the way tinyfiledialogs does when the user closes it
# without choosing: None for a file, folder, text or colour, 0 (cancel/no)
# for a question; a message box with only an OK button answers 1. Nothing is
# shown instead, and each call is written to Ren'Py's log.txt.


def _log(name, title):
    try:
        import renpy.display.log

        renpy.display.log.write(
            "RenPy-Vita: %s(%r) has no Vita dialog; answered as closed." % (name, title))
    except Exception:  # noqa: BLE001 - logging must not fail the game
        pass


def encode(s):
    if s is None:
        return None
    return s.encode("utf-8")


def notifyPopup(title, message, icon):
    _log("notifyPopup", title)
    return 0


def messageBox(title, message, dialogtype, icon, defaultbutton):
    _log("messageBox", title)
    return 1 if dialogtype == "ok" else 0


def inputBox(title, message, defaultinput=""):
    _log("inputBox", title)
    return None


def saveFileDialog(title, defaultPathAndFile, filters, singleFilterDescription):
    _log("saveFileDialog", title)
    return None


def openFileDialog(title, defaultPathAndFile, filters, singleFilterDescription, allowMultipleSelects=False):
    _log("openFileDialog", title)
    return None


def selectFolderDialog(title, defaultPath):
    _log("selectFolderDialog", title)
    return None


def colorChooser(title, initialColor=None):
    _log("colorChooser", title)
    return None
