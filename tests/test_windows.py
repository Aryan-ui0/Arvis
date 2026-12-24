"""Tests for finding, showing and closing the windows of open apps.

Run with: python tests/test_windows.py
"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arvis.control import computer_control as control
from arvis.control import open_windows

ARVIS = 4000

# Number: program, what it calls itself, title, sort, minimised, cloaked, process
WINDOWS = {
    1: ("explorer.exe", "Windows Explorer", "Program Manager", "Progman", 0, 0, 1),
    2: ("brave.exe", "Brave Browser", "Discord - Brave", "Chrome_WidgetWin_1", 1, 0, 2),
    3: ("brave.exe", "Brave Browser", "Spotify \u2013 Web Player - Brave", "Chrome_WidgetWin_1", 0, 0, 2),
    4: ("chrome.exe", "Google Chrome", "Brave - Google Search - Google Chrome", "Chrome_WidgetWin_1", 0, 0, 3),
    5: ("obs64.exe", "OBS Studio", "OBS 31.0 - Profile", "Qt", 1, 0, 5),
    6: ("vlc.exe", "VLC media player", "film.mkv - VLC media player", "Qt", 0, 0, 6),
    7: ("applicationframehost.exe", "Application Frame Host", "Settings", "ApplicationFrameWindow", 0, 1, 7),
    8: ("applicationframehost.exe", "Application Frame Host", "Calculator", "ApplicationFrameWindow", 0, 0, 7),
    9: ("windowsterminal.exe", "Windows Terminal Host", "brave", "CASCADIA", 0, 0, 9),
    10: ("pythonw.exe", "Python", "ARVIS", "Qt", 0, 0, ARVIS),
    11: ("explorer.exe", "Windows Explorer", "Downloads", "CabinetWClass", 0, 0, 1),
    12: ("telegram.exe", "Telegram Desktop", "Telegram (3)", "Qt", 1, 0, 12),
    13: ("arc.exe", "Arc", "WhatsApp", "Arc", 0, 0, 13),
    14: ("code.exe", "Visual Studio Code", "main.py - Arvis - Visual Studio Code", "Chrome_WidgetWin_1", 0, 0, 14),
    15: ("javaw.exe", "Java Platform SE", "Minecraft", "GLFW", 0, 0, 15),
}


class WindowTests(unittest.TestCase):

    def setUp(self):
        self.windows = dict(WINDOWS)
        win = open_windows.win
        folder = "C:\\Apps\\"
        for name, action in (
            ("list_windows", lambda: list(self.windows)),
            ("program_path", lambda w: folder + self.windows[w][0]),
            ("program", lambda w: self.windows[w][0]),
            ("description", lambda path: next(
                v[1] for v in WINDOWS.values() if folder + v[0] == path)),
            ("title", lambda w: self.windows[w][2]), ("kind", lambda w: self.windows[w][3]),
            ("is_minimised", lambda w: bool(self.windows[w][4])),
            ("is_cloaked", lambda w: bool(self.windows[w][5])),
            ("process_of", lambda w: self.windows[w][6]),
            ("is_open", lambda w: w in self.windows),
            ("ask_to_close", lambda w: self.windows.pop(w)),
        ):
            patch.object(win, name, action).start()
        patch.object(open_windows, "_descriptions", {}).start()
        patch.object(open_windows, "CLOSE_SECONDS", 0).start()
        patch.object(open_windows.os, "getpid", return_value=ARVIS).start()
        self.front = patch.object(win, "bring_to_front").start()
        self.start = patch.object(control.apps, "start").start()
        self.popen = patch.object(control.subprocess, "Popen").start()
        patch.object(control.apps, "installed", return_value={
            name: name + ".lnk" for name in ("Brave", "Discord", "OBS Studio (64bit)", "Telegram")
        }).start()
        self.addCleanup(patch.stopall)

    def find(self, name, real=""):
        return open_windows.find(name, control.PROGRAMS.get(name, ""), real)

    def test_finding(self):
        for name, wanted in (
            ("brave", [3, 2]), ("chrome", [4]), ("obs", [5]), ("vlc", [6]), ("telegram", [12]),
            ("vs code", [14]), ("calculator", [8]), ("file explorer", [11]), ("minecraft", [15]),
            # Only open as web pages, or hidden by Windows.
            ("discord", []), ("spotify", []), ("whatsapp", []), ("settings", []),
            # Never ARVIS itself or where it runs, and nothing vague.
            ("terminal", []), ("python", []), ("arvis", []), ("windows", []), ("microsoft", []), ("", []),
        ):
            self.assertEqual(self.find(name), wanted, name)
        self.assertEqual(self.find("obs studio", "OBS Studio (64bit)"), [5])

    def test_open_goes_to_the_window_that_is_there(self):
        self.windows = {2: WINDOWS[2]}  # everything is minimised
        self.assertEqual(control.handle_command("open brave").message, "Here's Brave.")
        self.assertEqual(self.front.call_args.args, (2, {"brave.exe"}))
        self.start.assert_not_called()

    def test_open_starts_it_otherwise(self):
        control.handle_command("open discord")
        self.start.assert_called_once_with("Discord.lnk")
        self.front.assert_not_called()

    def test_another_window(self):
        for text in ("open a new brave window", "open another brave", "open brave in a new window"):
            self.start.reset_mock()
            control.handle_command(text)
            self.start.assert_called_once_with("Brave.lnk")
        with patch.object(control, "find_chrome", return_value="chrome.exe"):
            control.handle_command("open a new chrome window")
        self.popen.assert_called_once_with(["chrome.exe"])
        self.front.assert_not_called()

    def test_windows_refuses(self):
        self.front.side_effect = open_windows.win.NotInFront
        result = control.handle_command("open brave")
        self.assertFalse(result.ok)
        self.assertIn("already open", result.message)

    def test_closing_any_app(self):
        for text, gone in (("close Brave", {2, 3}), ("close the obs app", {5}), ("quit telegram", {12}),
                           ("close all chrome windows", {4}), ("close VLC", {6})):
            self.windows = dict(WINDOWS)
            result = control.handle_command(text)
            self.assertTrue(result.needs_confirmation, text)
            self.assertEqual(self.windows, WINDOWS)
            done = control.execute_action(*result.action, confirmed=True)
            self.assertTrue(done.message.startswith("Closed"), done.message)
            self.assertEqual(set(WINDOWS) - set(self.windows), gone, text)

    def test_not_open(self):
        self.assertEqual(control.handle_command("close discord").message, "Discord isn't open.")
        self.assertIsNone(control.handle_command("close the door"))
        self.assertIsNone(control.handle_command("close brave and open chrome"))

    def test_apps_that_stay(self):
        self.assertFalse(control.handle_command("close the terminal").needs_confirmation)
        with patch.object(open_windows, "contains_arvis", return_value=True):
            self.assertIn("closes me too", control.handle_command("close vs code").message)


if __name__ == "__main__":
    unittest.main()
