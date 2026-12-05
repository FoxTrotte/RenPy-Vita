# RenPy-Vita stand-in for the upstream Cython module renpy.tfd.
#
# Upstream builds renpy/tfd.pyx around tinyfiledialogs, which shows the
# desktop's own dialogs (Windows and macOS APIs, or zenity/kdialog on Linux)
# to pick a file or folder, ask a question or type a line of text. The Vita
# has none of that, so the module is not built (build_renpy_native.sh).
# Ren'Py imports it inside try/except ImportError and registers it as
# _renpytfd for games; some games import _renpytfd on every platform except
# Android (WaniGame: to export and import the player's drawings,
# TEST_REPORT 7bu), so without it they cannot start.
#
# Every dialog here answers the way tinyfiledialogs does when the user closes
# it without choosing: None for a file, folder, text or colour, 0 (cancel/no)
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
