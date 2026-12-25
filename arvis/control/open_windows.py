"""Finds the windows of an app that is already open, to go to it or close it.

An app is recognised by its program's file name, by what the program calls
itself, or by the name in its title.
"""

import os
import re

from arvis.control import windows_input as win
from arvis.control.browser import BROWSERS

# ARVIS may be running in one of these.
TERMINALS = {
    "cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "conhost.exe",
    "openconsole.exe", "python.exe", "pythonw.exe", "py.exe"
}
TERMINAL_NAMES = {
    "command prompt", "powershell", "windows powershell", "terminal", "windows terminal",
    "cmd", "python"
}
# Store apps all share one of these, so only their title says which is which.
SHARED = {"applicationframehost.exe", "systemsettings.exe", "textinputhost.exe"}
# Too common to say which app is meant.
VAGUE = {"microsoft", "windows", "google", "app", "application", "desktop", "host", "window", "the"}

CLOSE_SECONDS = 3

_descriptions = {}


def is_terminal(name):
    return name in TERMINAL_NAMES


def _plain(text):
    return " ".join(re.findall(r"\w+", text.lower()))


def _inside(words, text):
    return bool(words) and f" {words} " in f" {text} "


def _description(path):
    if path not in _descriptions:
        try:
            _descriptions[path] = _plain(win.description(path))
        except (OSError, ValueError):
            _descriptions[path] = ""
    return _descriptions[path]


def find(name, program="", real=""):
    """The app's windows, the most recently used first.

    program is its file name if that is known, and real its name in the Start menu.
    """

    wanted = {word for word in (_plain(name), _plain(real)) if word and word not in VAGUE}
    if not wanted or is_terminal(name):
        return []

    def fits(window, file, path):
        """How sure this is: 3 for its program, 2 for its description, 1 for its title."""

        if file in SHARED and win.is_cloaked(window):
            return 0  # closed, but kept ready by Windows
        if program and file == program.lower():
            return 3
        title = win.title(window).lower()
        # "Song - Brave" is Brave, but "Brave - Google Search" is only about it.
        last = _plain(re.split(r"\s[-\u2013\u2014|]\s", title)[-1])
        if file in SHARED:
            return int(_plain(title) in wanted or last in wanted)
        if program:
            return 0

        stem = _plain(os.path.splitext(file)[0]).replace(" ", "")
        for words in wanted:
            joined = words.replace(" ", "")
            # Some add 32 or 64, such as obs64.exe.
            if joined in (stem, re.sub(r"(?:32|64)$", "", stem)):
                return 3
        about = _description(path)
        if any(_inside(words, about) for words in wanted):
            return 2
        if len(about) > 3 and about not in VAGUE and _inside(about, _plain(real)):
            return 2
        # A web page can be called anything, so a browser's title says nothing.
        return int(last in wanted and file not in BROWSERS)

    found = []
    for window in win.list_windows():
        path = win.program_path(window)
        file = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if not file or file in TERMINALS or win.process_of(window) == os.getpid():
            continue
        # The desktop and the taskbar belong to File Explorer too.
        if file == "explorer.exe" and (
                program != "explorer.exe" or win.kind(window) != "CabinetWClass"):
            continue
        sure = fits(window, file, path)
        if sure:
            found.append((sure, file, window))

    if not found:
        return []
    best, file, _ = max(found, key=lambda item: item[0])
    windows = [window for sure, name_, window in found if sure == best and name_ == file]
    return sorted(windows, key=win.is_minimised)  # keeps the order otherwise


def show(window):
    """Bring a window to the front, also when it is minimised."""
    try:
        win.bring_to_front(window, {win.program(window)})
    except win.NotInFront:
        return False
    return True


def close(windows):
    """Ask windows to close. Returns whether they all did."""
    for window in windows:
        win.ask_to_close(window)
    return bool(win.wait(lambda: not any(win.is_open(window) for window in windows), CLOSE_SECONDS))


def contains_arvis(windows):
    """Whether ARVIS was started from this app, such as the terminal in VS Code."""
    try:
        import psutil
        parents = {process.pid for process in psutil.Process().parents()}
        return any(win.process_of(window) in parents for window in windows)
    except Exception:  # only used for a warning
        return False
