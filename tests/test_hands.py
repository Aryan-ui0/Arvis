"""Tests for hand control, with a pretend camera and drawn hands.

Run with: python tests/test_hands.py
"""

import os
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import pyaudio  # noqa: F401
except ImportError:
    sys.modules["pyaudio"] = MagicMock(paContinue=0, paInt16=8)

from arvis.control import computer_control as control
from arvis.vision import hand_control, hand_tracker
from arvis.vision.gestures import Gestures, shape_of

WIDTH = 640


def hand(shape, x=320, y=300, palm=80, turned=0):
    """The 21 points of an upright hand. y is where the wrist is."""
    out = {"palm": "1111", "two": "1100", "pinch": "0111", "fist": "0000", "one": "1000"}[shape]
    points = [(0, 0), (-0.35, -0.2), (-0.6, -0.45), (-0.8, -0.65), (-0.95, -0.85)]
    for finger, up in enumerate(out):
        side = -0.35 + finger * 0.23
        ends = (1.0, 1.45, 1.7, 1.9) if up == "1" else (1.0, 1.2, 0.95, 0.75)
        points += [(side, -height) for height in ends]
    if shape == "pinch":
        points[4], points[8] = (-0.6, -1.3), (-0.5, -1.35)
    elif shape != "palm":
        points[4] = (-0.1, -0.85)
    points = np.array(points) * palm
    return hand_tracker._turn(points, np.radians(turned)) + (x, y)


class GestureTests(unittest.TestCase):

    def setUp(self):
        self.gestures = Gestures()
        self.now = 100.0

    def show(self, seconds, shape, start=300, end=None, **how):
        """Hold a shape while moving it, and return the totals."""
        totals = {}
        count = max(1, round(seconds * 15))
        for i in range(count):
            self.now += 1 / 15
            y = start + ((start if end is None else end) - start) * (i + 1) / count
            points = None if shape is None else hand(shape, y=y, **how)
            for name, amount in self.gestures.update(points, WIDTH, self.now):
                totals[name] = totals.get(name, 0) + (amount or 1)
        return totals

    def test_shapes(self):
        for shape in ("palm", "two", "pinch", "fist"):
            for palm in (45, 80, 140):
                for turned in (-25, 0, 25):
                    self.assertEqual(shape_of(hand(shape, palm=palm, turned=turned), WIDTH),
                                     shape, (palm, turned))
        self.assertIsNone(shape_of(hand("one"), WIDTH))
        self.assertIsNone(shape_of(hand("palm", palm=20), WIDTH))     # too far away
        self.assertIsNone(shape_of(hand("palm", turned=90), WIDTH))   # resting
        self.assertIsNone(shape_of(hand("palm", turned=180), WIDTH))  # hanging down

    def test_palm_pauses_once(self):
        self.assertEqual(self.show(0.6, "palm"), {})
        self.assertEqual(self.show(3, "palm"), {"pause": 1})
        self.show(0.5, None)
        self.assertEqual(self.show(1.2, "palm"), {"pause": 1})

    def test_waving_does_nothing(self):
        for i in range(8):
            self.assertEqual(self.show(0.35, "palm", start=320 if i % 2 else 200,
                                       end=200 if i % 2 else 320), {})

    def test_scrolling(self):
        self.assertEqual(self.show(1, "two"), {})
        up = self.show(0.5, "two", 300, 220)
        up = up.get("scroll", 0) + self.show(1, "two", 220).get("scroll", 0)
        self.assertGreater(up, 5)
        self.assertLess(up, 20)
        self.show(1, "two", 220, 380)
        self.assertLess(self.show(1, "two", 380)["scroll"], -4)
        self.show(0.3, None)
        self.assertEqual(self.show(1, None), {})

    def test_lowering_the_arm_does_not_scroll(self):
        self.show(1, "two", 200)
        dropped = self.show(0.3, "two", 200, 470).get("scroll", 0)
        self.assertLessEqual(abs(dropped), 1)
        self.assertEqual(self.show(1, None), {})

    def test_volume_follows_the_hand(self):
        self.show(0.5, "pinch", 300)
        self.assertAlmostEqual(self.show(1.5, "pinch", 300, 220)["volume"], 6, delta=1)
        self.assertEqual(self.show(1, "pinch", 220).get("volume", 0) // 2, 0)
        self.assertAlmostEqual(self.show(1.5, "pinch", 220, 300)["volume"], -6, delta=1)

    def test_opening_the_hand_after_scrolling_does_not_pause(self):
        self.show(1, "two")
        self.assertEqual(self.show(1, "palm"), {})
        self.assertEqual(self.show(1.5, "palm"), {"pause": 1})

    def test_fist_and_flicker(self):
        self.assertEqual(self.show(1.5, "fist"), {"stop": 1})
        # One wrong picture changes nothing.
        self.show(0.07, "palm")
        self.assertEqual(self.show(1, "fist"), {})


class Camera:
    """Gives numbers instead of pictures, 30 times a second."""

    def __init__(self, works=True):
        self.works, self.released = works, False

    def grab(self):
        time.sleep(0.005)
        return self.works

    def retrieve(self):
        return True, np.zeros((480, WIDTH, 3), np.uint8)

    def release(self):
        self.released = True


class HandControlTests(unittest.TestCase):

    def setUp(self):
        self.camera, self.shown, self.keys = Camera(), [], []
        self.points = None
        self.tracker = MagicMock(find=lambda picture: self.points)
        for where, name, value in (
            (hand_tracker, "download", lambda: "model"),
            (hand_tracker, "HandTracker", lambda path: self.tracker),
            (hand_control, "_open_camera", lambda number: self.camera),
            (hand_control, "show_status", self.shown.append),
            (control, "_press_key", lambda key, times=1: self.keys.append((key, times))),
        ):
            patcher = patch.object(where, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(hand_control.turn_off)

    def wait(self, check):
        end = time.monotonic() + 4
        while not check() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(check())

    def test_on_and_off(self):
        self.assertTrue(control.handle_command("turn on hand control").ok)
        self.assertTrue(hand_control.is_on())
        self.points = hand("palm")
        self.wait(lambda: self.keys)
        self.assertEqual(self.keys, [(control.MEDIA_KEYS["play_pause"], 1)])
        self.assertIn("Play / pause", self.shown)
        self.assertIn("off", control.handle_command("turn off the camera").message)
        self.assertTrue(self.camera.released)
        self.assertEqual(self.shown[-1], "")
        self.assertFalse(hand_control.is_on())
        # Turning it off twice is fine, and it can start again.
        self.assertTrue(control.handle_command("stop hand control").ok)
        self.assertTrue(control.handle_command("hand control").ok)
        self.assertTrue(hand_control.is_on())
        control.handle_command("hand control")
        self.assertFalse(hand_control.is_on())

    def test_turns_itself_off(self):
        with patch.dict(control.SETTINGS, hand_control_minutes=0.005):
            control.handle_command("start hand gestures")
            self.wait(lambda: not hand_control.is_on())
        self.wait(lambda: self.camera.released)

    def test_problems_are_explained(self):
        def fail(error):
            return patch.object(hand_control, "_open_camera", side_effect=error)
        for error, words in ((hand_control.CameraProblem(), "can't use the camera"),
                             (ImportError("cv2"), "one more install"),
                             (OSError("no internet"), "internet")):
            with fail(error):
                result = control.handle_command("turn on hand control")
            self.assertFalse(result.ok)
            self.assertIn(words, result.message)
            self.assertFalse(hand_control.is_on())
            self.assertEqual(self.shown[-1], "")

    def test_unplugged_camera(self):
        control.handle_command("turn on hand control")
        self.camera.works = False
        self.wait(lambda: self.camera.released)
        self.assertFalse(hand_control.is_on())

    def test_the_model_cannot_use_the_camera(self):
        from arvis.voice import arvis_voice
        result = arvis_voice.run_tool_call({"name": "hand_control", "arguments": '{"on": true}'})
        self.assertFalse(result.ok)
        self.assertFalse(hand_control.is_on())
        self.assertNotIn("hand_control", {t["function"]["name"] for t in control.TOOLS})

    def test_other_sentences_do_not_start_it(self):
        for text in ("hand", "my hand", "my hand hurts", "on the other hand", "camera",
                     "turn on the camera"):
            self.assertIsNone(control.handle_command(text), text)
        self.assertFalse(hand_control.is_on())

    def test_scrolls_only_a_browser(self):
        win = control.browser.win
        rolled = []
        with patch.object(win, "find_window", return_value=7) as find, \
                patch.object(win, "own_window_in_front", return_value=False) as ours, \
                patch.object(win, "bring_to_front") as front, \
                patch.object(win, "roll", lambda programs, window, steps: rolled.append(steps)):
            self.assertEqual(control._gesture("scroll", -3), "Scrolling down")
            front.assert_not_called()
            ours.return_value = True
            control._gesture("scroll", 2)
            front.assert_called_once()
            find.return_value = None
            self.assertIn("Open a browser", control._gesture("scroll", 1))
        self.assertEqual(rolled, [-3, 2])
        with patch.object(win, "find_window", return_value=7), \
                patch.object(win, "own_window_in_front", return_value=False), \
                patch.object(win, "roll", side_effect=win.NotInFront):
            self.assertIn("Click on your browser", control._gesture("scroll", 1))

    def test_fist_only_matters_while_talking(self):
        with patch.object(control, "stop_talking", MagicMock(return_value=True)) as stop:
            self.assertEqual(control._gesture("stop", 0), "Stopped talking")
            stop.return_value = False
            self.assertIsNone(control._gesture("stop", 0))
        self.assertIsNone(control._gesture("buy", 1))
        self.assertEqual(self.keys, [])

    def test_a_bad_download_is_not_kept(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "models", "hand.task")
            answer = MagicMock()
            answer.__enter__.return_value.read.return_value = b"not a model"
            with patch.object(hand_tracker.urllib.request, "urlopen", return_value=answer):
                with self.assertRaises(ValueError):
                    DOWNLOAD(path)
            self.assertEqual(os.listdir(os.path.dirname(path)), [])

    def test_badge(self):
        from PySide6.QtWidgets import QApplication
        from arvis.window.ui_widgets import HandBadge
        app = QApplication.instance() or QApplication([])
        badge = HandBadge()
        badge.show_status("Scrolling up")
        self.assertTrue(badge.isVisible())
        self.assertTrue(app.primaryScreen().geometry().contains(badge.geometry()))
        badge.show_status("")
        self.assertFalse(badge.isVisible())


DOWNLOAD = hand_tracker.download

if __name__ == "__main__":
    unittest.main()
