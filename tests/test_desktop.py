"""Tests for the Windows parts, using stand-ins. Run with: python tests/test_desktop.py"""

import ctypes
import os
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import pyaudio  # noqa: F401
except ImportError:
    sys.modules["pyaudio"] = MagicMock(paContinue=0, paInt16=8)

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from arvis.voice import arvis_voice
from arvis.control import desktop
import main

app = QApplication.instance() or QApplication([])


class FakeRegistry(MagicMock):
    """Just enough of winreg, with the values in a dictionary."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        values = self.values_ = {}

        def read(key, name):
            if name not in values:
                raise FileNotFoundError(name)
            return values[name], 1

        def delete(key, name):
            if values.pop(name, None) is None:
                raise FileNotFoundError(name)

        self.QueryValueEx = read
        self.DeleteValue = delete
        self.SetValueEx = lambda key, name, _, kind, value: values.update({name: value})


class DesktopTests(unittest.TestCase):

    def test_start_with_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            python = os.path.join(folder, "pythonw.exe")
            registry = FakeRegistry()
            with patch.dict(sys.modules, winreg=registry), \
                    patch.object(desktop, "on_windows", True), \
                    patch.object(sys, "executable", os.path.join(folder, "python.exe")):
                self.assertFalse(desktop.starts_with_windows())
                with self.assertRaises(OSError):
                    desktop.set_start_with_windows(True)
                open(python, "w").close()
                desktop.set_start_with_windows(True)
                self.assertTrue(desktop.starts_with_windows())
                command = registry.values_["ARVIS"]
                self.assertTrue(command.startswith(f'"{python}" "'))
                self.assertTrue(command.endswith('main.py" --background'))
                desktop.set_start_with_windows(False)
                desktop.set_start_with_windows(False)
                self.assertEqual(registry.values_, {})

    def test_hotkey_names(self):
        for text, keys in (("ctrl+alt+j", (3, 0x4A)), ("Ctrl + Shift + Space", (6, 0x20)),
                           ("win+f5", (8, 0x74)), ("alt+7", (1, 0x37))):
            self.assertEqual(desktop.parse_hotkey(text), keys)
        for text in ("j", "ctrl+", "ctrl+nope", "foo+j", "ctrl+f13", ""):
            self.assertIsNone(desktop.parse_hotkey(text), text)

    def test_hotkey_is_heard(self):
        pressed = threading.Event()
        user32 = MagicMock()
        ids = [0x0312, 0]

        def get_message(pointer, *_):
            ctypes.cast(pointer, ctypes.POINTER(wintypes.MSG)).contents.message = ids.pop(0)
            return len(ids)

        user32.GetMessageW = get_message
        with patch.object(desktop, "on_windows", True), \
                patch.object(ctypes, "windll", MagicMock(user32=user32), create=True):
            desktop.watch_hotkey("ctrl+alt+j", pressed.set)
            self.assertTrue(pressed.wait(3))
        user32.RegisterHotKey.assert_called_once_with(None, 1, 3 | 0x4000, 0x4A)

    def test_second_copy_opens_the_first(self):
        name = f"arvis-test-{os.getpid()}"
        first, second = desktop.SingleInstance(name), desktop.SingleInstance(name)
        shown = []
        first.show_requested.connect(lambda: shown.append(1))
        self.assertFalse(first.already_running())
        first.listen()

        def wait():
            end = time.time() + 1
            while not shown and time.time() < end:
                app.processEvents()

        self.assertTrue(second.already_running(show=False))
        wait()
        self.assertEqual(shown, [])
        self.assertTrue(second.already_running())
        wait()
        self.assertEqual(shown, [1])

    def test_closing_hides_only_when_asked(self):
        for stay, background, windows_closing, hides in (
            (False, False, False, False), (True, False, False, True),
            (False, True, False, True), (True, True, True, False),
        ):
            worker = MagicMock()
            worker.is_alive.return_value = False
            with patch.dict(main.computer_control.SETTINGS, stay_in_tray=stay), \
                    patch.object(arvis_voice, "request_shutdown") as shutdown, \
                    patch.object(main.QApplication, "quit") as quit_:
                window = main.ARVISWindow(worker, background)
                window.tray = MagicMock()
                window.show()
                if windows_closing:
                    window.let_windows_close()
                event = QCloseEvent()
                window.closeEvent(event)
                self.assertEqual(event.isAccepted(), not hides)
                self.assertEqual(shutdown.called, not hides)
                self.assertEqual(quit_.called, not hides)
                self.assertFalse(window.isVisible())
                window.quit()
                window.quit()
                shutdown.assert_called_once()

    def test_logo_has_every_size_windows_uses(self):
        from PySide6.QtGui import QIcon
        icon = QIcon(os.path.join(main.ROOT, "assets", "arvis.ico"))
        sizes = {size.width() for size in icon.availableSizes()}
        self.assertLessEqual({16, 24, 32, 48, 256}, sizes)

    def test_messages_go_to_a_file_without_a_console(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(main, "ROOT", folder), \
                    patch.object(sys, "stdout", None), patch.object(sys, "stderr", None):
                main.keep_a_log()
                print("hello")
                sys.stdout.close()
            with open(os.path.join(folder, "arvis_data", "arvis.log")) as file:
                self.assertEqual(file.read(), "hello\n")


if __name__ == "__main__":
    unittest.main()
