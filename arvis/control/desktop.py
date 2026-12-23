"""How ARVIS fits into Windows: starting with it, the shortcut keys, and
making sure only one copy runs."""

import ctypes
import getpass
import os
import sys
import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from arvis.paths import ROOT


# ==================================================
# STARTING WITH WINDOWS
# ==================================================
# One entry in the list of programs Windows starts for this user. It needs no
# administrator rights and also appears in Task Manager > Startup apps.

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "ARVIS"

on_windows = sys.platform == "win32"


def startup_command():
    # pythonw.exe is Python without the black console window.
    python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(python):
        raise OSError("pythonw.exe is missing from your Python folder.")
    return f'"{python}" "{os.path.join(ROOT, "main.py")}" --background'


def starts_with_windows():
    if not on_windows:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == startup_command()
    except OSError:
        return False


def set_start_with_windows(enabled):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


# ==================================================
# SHORTCUT KEYS THAT WORK IN ANY APP
# ==================================================

_MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
_NO_REPEAT = 0x4000
_WM_HOTKEY = 0x0312


def parse_hotkey(text):
    """Turn "ctrl+alt+j" into Windows key codes, or None if it isn't valid."""
    *modifiers, key = [part.strip() for part in text.lower().split("+")]
    if not modifiers or any(name not in _MODIFIERS for name in modifiers):
        return None
    if len(key) == 1 and key.isascii() and key.isalnum():
        code = ord(key.upper())
    elif key == "space":
        code = 0x20
    elif key[:1] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 12:
        code = 0x6F + int(key[1:])
    else:
        return None
    return sum(_MODIFIERS[name] for name in set(modifiers)), code


def watch_hotkey(text, pressed):
    """Call pressed() from a background thread whenever the keys are used."""

    if not on_windows or not text.strip():
        return
    keys = parse_hotkey(text)
    if keys is None:
        print(f"\n[SHORTCUT] {text!r} isn't a shortcut I understand.")
        return

    def watch():
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, keys[0] | _NO_REPEAT, keys[1]):
            print(f"\n[SHORTCUT] Another app already uses {text}.")
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == _WM_HOTKEY:
                pressed()

    threading.Thread(target=watch, name="ARVIS-Shortcut", daemon=True).start()


# ==================================================
# ONLY ONE ARVIS
# ==================================================

class SingleInstance(QObject):
    """Two copies would both answer you, so a second one opens the first."""

    show_requested = Signal()

    def __init__(self, name=None):
        super().__init__()
        self.name = name or f"ARVIS-{getpass.getuser()}"
        self.server = None

    def already_running(self, show=True):
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(500):
            return False
        if show:
            if on_windows:
                # Lets the running copy come to the front.
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            socket.write(b"show")
            socket.waitForBytesWritten(500)
        socket.disconnectFromServer()
        return True

    def listen(self):
        QLocalServer.removeServer(self.name)  # left over from a crash
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.server.listen(self.name)

    def _connected(self):
        socket = self.server.nextPendingConnection()
        if socket is None:
            return
        # The other copy sends its word straight away.
        if not socket.bytesAvailable():
            socket.waitForReadyRead(300)
        wants_window = b"show" in bytes(socket.readAll())
        socket.close()
        socket.deleteLater()
        if wants_window:
            self.show_requested.emit()
