"""Tests for playing Spotify songs, with a stand-in for Windows.

Run with: python tests/test_spotify.py
"""

import ctypes
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arvis.control import computer_control as control
from arvis.control import spotify
from arvis.control import windows_input as win


class FakeWindows:
    """One Spotify window (7) and one other window (5)."""

    def __init__(self, title="Spotify Free", running=True, can_focus=True, plays="Artist - Song"):
        self.title, self.running, self.can_focus = title, running, can_focus
        self.plays = plays
        self.front = 5
        self.keys = []
        self.text = ""
        self.steal_focus = False

    def GetWindowThreadProcessId(self, window, process):
        ctypes.cast(process, ctypes.POINTER(ctypes.c_uint32)).contents.value = window.value

    def GetWindowTextW(self, window, buffer, size):
        buffer.value = self.title if window.value == 7 else "My document"

    def IsWindowVisible(self, window):
        return 1

    def IsIconic(self, window):
        return 0

    def EnumWindows(self, check, _):
        for window in (5, 7) if self.running else (5,):
            if not check(window, None):
                break

    def keybd_event(self, *_):
        pass

    def ShowWindow(self, window, how):
        pass

    def SetForegroundWindow(self, window):
        if self.can_focus:
            self.front = window.value

    def GetForegroundWindow(self):
        return self.front

    def SendInput(self, count, inputs, size):
        assert self.front == 7, "typed into the wrong window"
        for item in inputs[:count]:
            key = item.either.key
            if key.flags == win.UNICODE:
                self.text += chr(key.scan)
            elif not key.flags:
                self.keys.append(key.key)
        if self.text and self.steal_focus:
            self.front = 5
        if self.keys[-2:] == [win.SHIFT, win.ENTER] and self.plays:
            self.title = self.plays


class SpotifyTests(unittest.TestCase):

    def play(self, windows, query="believer"):
        def start(address):
            self.opened.append(address)
            windows.running = True

        self.opened = []
        clock = iter(range(10_000))
        program = lambda window: "spotify.exe" if window == 7 else "winword.exe"
        with patch.object(ctypes, "windll", MagicMock(user32=windows), create=True), \
                patch.object(win, "program", program), \
                patch.object(spotify.time, "sleep"), \
                patch.object(spotify.time, "monotonic", lambda: next(clock)), \
                patch.object(os, "startfile", start, create=True):
            return control.execute_action("play_spotify", {"query": query})

    def test_plays_and_says_what_is_really_playing(self):
        windows = FakeWindows()
        result = self.play(windows, "tum hi ho\n\tarijit")
        self.assertEqual((result.ok, result.message), (True, "Playing Artist - Song on Spotify."))
        self.assertEqual(windows.text, "tum hi ho arijit")
        self.assertEqual(windows.keys, [win.CTRL, ord("K"), win.SHIFT, win.ENTER])
        self.assertEqual(self.opened, [])

    def test_starts_spotify_first(self):
        self.assertTrue(self.play(FakeWindows(running=False)).ok)
        self.assertEqual(self.opened, ["spotify:"])

    def test_never_types_into_another_window(self):
        windows = FakeWindows(can_focus=False)
        self.assertFalse(self.play(windows, "a & b/c").ok)
        self.assertEqual((windows.text, windows.keys), ("", []))
        self.assertEqual(self.opened, ["spotify:search:a%20%26%20b%2Fc"])
        windows = FakeWindows()
        windows.steal_focus = True
        self.assertFalse(self.play(windows).ok)
        self.assertNotIn(win.ENTER, windows.keys)

    def test_does_not_claim_a_song_that_never_started(self):
        for title in ("Spotify Free", "Other - Tune"):
            result = self.play(FakeWindows(title=title, plays=None))
            self.assertFalse(result.ok)
            self.assertIn("opened the Spotify results", result.message)

    def test_song_that_is_already_playing(self):
        same = "Imagine Dragons - Believer"
        self.assertTrue(self.play(FakeWindows(title=same, plays=same)).ok)

    def test_ad_first(self):
        self.assertIn("ad first", self.play(FakeWindows(plays="Advertisement")).message)

    def test_not_installed(self):
        with patch.object(spotify, "play", side_effect=OSError("no app")):
            result = control.play_spotify("believer")
        self.assertFalse(result.ok)
        self.assertIn("YouTube instead", result.message)

    @unittest.skipUnless(ctypes.sizeof(ctypes.c_void_p) == 8, "64-bit only")
    def test_key_press_has_the_size_windows_expects(self):
        self.assertEqual(ctypes.sizeof(win.Input), 40)

    def test_phrases(self):
        with patch.object(spotify, "play", side_effect=lambda query: query):
            for text, song in (
                ("play Believer on Spotify", "Believer"),
                ("Jarvis, can you play Tum Hi Ho in spotify please", "Tum Hi Ho"),
                ("open spotify and play Shape of You", "Shape of You"),
                ("open Spotify and play Kesariya on Spotify", "Kesariya"),
            ):
                self.assertEqual(control.handle_command(text).message,
                                 f"Playing {song} on Spotify.", text)
            for text in ("play some music on spotify", "open spotify and play a song",
                         "play believer on spotify and open chrome", "play believer"):
                self.assertIsNone(control.handle_command(text), text)


if __name__ == "__main__":
    unittest.main()
