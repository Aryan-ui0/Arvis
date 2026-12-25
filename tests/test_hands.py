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

from arvis import downloads
from arvis.control import computer_control as control
from arvis.vision import hand_control, hand_tracker
from arvis.vision.gestures import Gestures, shape_of
from arvis.vision.pointer import Pointer

WIDTH = 640


def hand(shape, x=320, y=300, palm=80, turned=0):
    """The 21 points of an upright hand. y is where the wrist is."""
    out = {"palm": "1111", "two": "1100", "pinch": "0111", "fist": "0000", "one": "1000", "three": "1110"}[shape]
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
        for shape in ("one", "palm", "two", "three", "pinch", "fist"):
            for palm in (45, 80, 140):
                for turned in (-25, 0, 25):
                    self.assertEqual(shape_of(hand(shape, palm=palm, turned=turned), WIDTH),
                                     shape, (palm, turned))
        self.assertEqual(shape_of(hand("palm", palm=20), WIDTH), "far")
        self.assertEqual(shape_of(hand("palm", turned=90), WIDTH), "tilted")   # resting
        self.assertEqual(shape_of(hand("palm", turned=180), WIDTH), "tilted")  # hanging down

    def test_fingers_pointing_at_the_camera(self):
        """The picture shows short fingers, but in 3D they are straight."""
        flat = hand("two")
        flat[5:, 1] = 300 - (300 - flat[5:, 1]) * 0.6
        spatial = np.column_stack([hand("two"), np.zeros(21)]) / 1000
        flat[[8, 12]] = flat[[6, 10]] + (0, 5)
        self.assertNotEqual(shape_of(flat, WIDTH), "two")
        self.assertEqual(shape_of(flat, WIDTH, spatial), "two")

    def test_palm_pauses_once(self):
        self.assertEqual(self.show(0.6, "palm"), {})
        self.assertEqual(self.show(3, "palm"), {"pause": 1})
        self.show(0.5, None)
        self.assertEqual(self.show(1.2, "palm"), {"pause": 1})

    def test_waving_does_nothing(self):
        for i in range(8):
            self.assertEqual(self.show(0.35, "palm", start=320 if i % 2 else 200,
                                       end=200 if i % 2 else 320), {})

    def test_scrolling_needs_no_movement(self):
        up = self.show(2, "one")["scroll"]
        self.assertGreater(up, 8)
        self.assertLess(up, 25)
        down = self.show(2, "two")["scroll"]
        self.assertLess(down, -8)
        # It speeds up, and stops with the hand.
        self.assertLess(self.show(2, "two")["scroll"], down)
        self.assertEqual(self.show(1, None), {})
        self.assertEqual(self.show(1, "fist"), {"stop": 1})

    def test_scrolling_while_moving_or_shaky(self):
        self.assertLess(self.show(1.5, "two", 200, 420)["scroll"], -4)
        self.show(0.5, None)
        total = 0
        for _ in range(12):  # every third picture is unclear
            total += self.show(0.13, "two").get("scroll", 0)
            total += self.show(0.06, None).get("scroll", 0)
        self.assertLess(total, -4)

    def test_slow_camera(self):
        now, total = 0, 0
        for _ in range(12):  # 5 pictures a second, over 2.4 seconds
            now += 0.2
            total += sum(n for _, n in self.gestures.update(hand("one"), WIDTH, now))
        self.assertGreater(total, 8)

    def test_three_fingers_change_tab(self):
        self.assertEqual(self.show(0.4, "three"), {})
        self.assertEqual(self.show(0.4, "three"), {"next": 1})
        self.assertEqual(self.show(2.6, "three"), {"next": 2})
        # Opening the whole hand passes through three fingers.
        self.show(0.5, None)
        self.show(0.3, "three")
        self.assertEqual(self.show(0.5, "palm"), {})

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


def pointing(x, y, closed=0.0, palm=80):
    """A hand with its fingertip at x, y. closed goes from 0 to 1, a pinch.

    As in real life, the fingertip comes down to meet the thumb.
    """
    points = hand("one", palm=palm)
    tip, thumb = points[8].copy(), points[4] + (-0.5 * palm, 0.1 * palm)
    meet = tip * 0.7 + thumb * 0.3
    points[8] = tip + (meet - tip) * closed
    points[7] = points[7] + (meet - tip) * closed * 0.6
    points[4] = thumb + (meet - thumb) * closed
    return points + (np.array([x, y]) - tip)


class PointerTests(unittest.TestCase):

    def setUp(self):
        self.pointer, self.now, self.done = Pointer(), 50.0, []
        self.noise = np.random.default_rng(3)

    def show(self, seconds, start=(320, 200), end=None, closed=(0, 0), points=True, shape=None):
        count = max(1, round(seconds * 25))
        end, done = end or start, []
        for i in range(count):
            self.now += 1 / 25
            part = (i + 1) / count
            x, y = (a + (b - a) * part for a, b in zip(start, end))
            seen = None
            if points:
                seen = hand(shape, x=x, y=y + 100) if shape else pointing(
                    x, y, closed[0] + (closed[1] - closed[0]) * part)
                seen = seen + self.noise.normal(0, 0.4, (21, 2))
            done += self.pointer.update(seen, (640, 480), self.now)
        self.done += done
        return done

    def click_at(self, spot):
        self.show(0.16, spot, closed=(0, 1))
        self.show(0.1, spot, closed=(1, 1))
        self.show(0.16, spot, closed=(1, 0))

    def clicks(self):
        return [spot for name, spot in self.done if name == "click"]

    def last(self):
        return [spot for name, spot in self.done if name == "move"][-1]

    def test_moves_across_the_whole_screen(self):
        # The picture is mirrored: your right is the left of the picture.
        for spot, wanted in (((525, 58), (0, 0)), ((115, 326), (1, 1)), ((320, 192), (0.5, 0.5)),
                             ((600, 20), (0, 0))):
            self.show(1, spot)
            np.testing.assert_allclose(self.last(), wanted, atol=0.01)
        self.assertEqual(self.clicks(), [])

    def test_steady_when_still_and_quick_when_moving(self):
        self.show(1)
        still = [spot for name, spot in self.show(1) if name == "move"]
        self.assertLess(np.std(still, axis=0).max(), 0.001)  # 2 pixels of 1920
        self.show(0.4, (320, 200), (160, 200))
        self.show(0.12, (160, 200))
        self.assertAlmostEqual(self.last()[0], 0.89, delta=0.03)

    def test_click_lands_where_you_pointed(self):
        self.show(1, (250, 150))
        aimed = self.last()
        self.click_at((250, 150))
        self.assertEqual(len(self.clicks()), 1)
        np.testing.assert_allclose(self.clicks()[0], aimed, atol=0.005)

    def test_a_click_happens_on_letting_go(self):
        self.show(1)
        self.show(0.2, closed=(0, 1))
        self.show(0.4, closed=(1, 1))
        self.assertEqual(self.clicks(), [])
        self.show(0.2, closed=(1, 0))
        self.assertEqual(len(self.clicks()), 1)
        # Held for long, it was something else.
        self.show(1)
        self.show(2, closed=(1, 1))
        self.show(1)
        self.assertEqual(len(self.clicks()), 1)

    def test_closing_or_lowering_the_hand_is_not_a_click(self):
        self.show(1)
        self.show(0.4, closed=(0, 1))
        self.show(0.6, shape="fist")
        self.show(1)
        self.show(0.2, closed=(0, 1))
        self.show(0.6, points=False)
        self.show(1)
        self.show(0.3, (320, 200), (320, 330), closed=(0, 1))
        self.show(0.3, (320, 330), closed=(1, 0))
        self.assertEqual(self.clicks(), [])

    def test_double_click_stays_on_one_spot(self):
        self.show(1)
        self.click_at((320, 200))
        self.click_at((323, 202))
        self.assertEqual(len(self.clicks()), 2)
        self.assertEqual(self.clicks()[0], self.clicks()[1])
        # Then it moves on as usual.
        self.show(1, (200, 150))
        self.assertGreater(self.last()[0], 0.7)

    def test_no_accidental_clicks(self):
        self.show(1, closed=(1, 1))              # already pinched when it appears
        self.assertEqual(self.clicks(), [])
        self.show(0.5, points=False)
        self.show(1, closed=(0, 0.6))            # almost, but not touching
        self.show(0.5, shape="fist")
        self.show(0.5, shape="palm")
        self.show(0.5, points=False)
        self.assertEqual(self.clicks(), [])

    def test_a_lost_picture_does_not_matter(self):
        self.show(1)
        self.show(0.08, points=False)
        self.click_at((320, 200))
        self.assertEqual(len(self.clicks()), 1)

    def test_other_shapes(self):
        self.show(0.5)
        for shape, up in (("two", False), ("three", True)):
            done = self.show(1, shape=shape)
            steps = sum(amount for name, amount in done if name == "scroll")
            self.assertGreater(steps if up else -steps, 2)
            self.assertNotIn("move", [name for name, _ in done])
        self.assertEqual([n for n, _ in self.show(1.2, shape="palm")], [])  # rests, no pause
        self.assertEqual([n for n, _ in self.show(1.2, shape="fist")], ["stop"])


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
        self.tracker = MagicMock(find=lambda picture: self.points, spatial=None)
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

    def test_scrolls_the_window_in_front(self):
        win = control.browser.win
        rolled = []
        with patch.object(win, "find_window", return_value=7) as find, \
                patch.object(win, "front_window", return_value=3), \
                patch.object(win, "own_window_in_front", return_value=False) as ours, \
                patch.object(win, "bring_to_front") as front, \
                patch.object(win, "roll", lambda window, steps: rolled.append((window, steps))):
            self.assertEqual(control._gesture("scroll", -3), "Scrolling down")
            front.assert_not_called()
            ours.return_value = True
            control._gesture("scroll", 2)
            front.assert_called_once()
            find.return_value = None
            self.assertIn("Open something", control._gesture("scroll", 1))
            find.return_value = 7
            front.side_effect = win.NotInFront
            self.assertIn("Click on the window", control._gesture("scroll", 1))
        self.assertEqual(rolled, [(3, -3), (3, 2)])

    def test_next_tab_only_in_a_browser(self):
        win = control.browser.win
        with patch.object(win, "press") as press:
            self.assertEqual(control._gesture("next", 0), "Next tab")
            press.assert_called_once_with(control.browser.BROWSERS, win.CTRL, win.TAB)
            press.side_effect = win.NotInFront
            self.assertIn("Click on your browser", control._gesture("next", 0))
        self.assertIsNone(control._gesture("close", 0))

    def test_finger_mouse(self):
        win = control.browser.win
        moves, clicks = [], []
        with patch.object(win, "point", lambda x, y: moves.append((x, y))), \
                patch.object(win, "click_here", lambda: clicks.append(moves[-1])):
            self.assertTrue(control.handle_command("turn on finger mouse").ok)
            self.assertTrue(hand_control.is_pointing())
            self.points = pointing(320, 200)
            self.wait(lambda: len(moves) > 15)
            self.points = pointing(320, 200, closed=1)
            time.sleep(0.4)
            self.points = pointing(320, 200)
            self.wait(lambda: clicks)
            self.assertIn("Click!", self.shown)
            # Off means back to gestures, with the camera still on.
            self.assertIn("gestures are back", control.handle_command("finger mouse off").message)
            self.assertTrue(hand_control.is_on())
            time.sleep(0.2)
            count = len(moves)
            time.sleep(0.2)
            self.assertEqual(len(moves), count)
        control.handle_command("hand mouse")
        self.assertTrue(hand_control.is_pointing())
        control.handle_command("turn off hand control")
        self.assertFalse(hand_control.is_on())
        self.assertFalse(hand_control.mouse)

    def test_finger_mouse_is_only_for_the_user(self):
        from arvis.voice import arvis_voice
        result = arvis_voice.run_tool_call({"name": "finger_mouse", "arguments": '{"on": true}'})
        self.assertFalse(result.ok)
        self.assertFalse(hand_control.is_on())
        for text in ("mouse", "my mouse is broken", "buy a mouse"):
            self.assertIsNone(control.handle_command(text), text)
        with patch.object(hand_control, "_open_camera", side_effect=hand_control.CameraProblem()):
            self.assertFalse(control.handle_command("finger mouse").ok)
        self.assertFalse(hand_control.mouse)

    def test_every_way_to_turn_it_off(self):
        for text in ("turn off hand control", "Turn of hand control.", "turn off and control",
                     "turn off hang control", "turn off handcontrol", "turn off hand control now",
                     "okay turn off hand control", "turn hand control off", "close hand control",
                     "turn the camera off", "turn off my webcam", "camera off", "stop the gestures",
                     "Jarvis, can you turn off the hand gesture control please"):
            with patch.object(hand_control, "is_on", return_value=True), \
                    patch.object(hand_control, "turn_off", return_value=True) as off:
                self.assertTrue(control.handle_command(text).ok, text)
                off.assert_called_once()
        with patch.object(hand_control, "is_on", return_value=True):
            for text in ("what kind of camera is good", "turn off the lights", "how are you",
                         "turn off the camera and open youtube"):
                self.assertIsNone(control.handle_command(text), text)

    def test_the_model_can_only_turn_it_off(self):
        from arvis.voice import arvis_voice
        control.handle_command("turn on hand control")
        self.assertTrue(arvis_voice.run_tool_call({"name": "camera_off", "arguments": "{}"}).ok)
        self.assertFalse(hand_control.is_on())

    def test_camera_view(self):
        from PySide6.QtWidgets import QApplication
        from arvis.window import arvis_ui
        from arvis.window.ui_widgets import CameraView
        QApplication.instance() or QApplication([])
        self.points = hand("two")
        control.handle_command("turn on hand control")
        self.wait(lambda: hand_control.picture is not None)
        self.assertEqual(hand_control.picture.shape, (300, 400, 3))
        self.assertGreater(hand_control.picture.max(), 0)  # the hand is drawn on it

        window = arvis_ui.MainWindow()
        window.show()
        self.assertTrue(window.camera_panel.isHidden())
        window.show_camera("Two fingers")
        self.assertTrue(window.camera_panel.isVisible())
        view = window.camera_panel.findChild(CameraView)
        with patch.object(CameraView, "source", lambda: hand_control.picture):
            view.refresh()
            self.assertIsNotNone(view.image)
            with patch.object(CameraView, "covered", True):  # during a screenshot
                view.refresh()
            self.assertIsNone(view.image)
        window.camera_off_requested.connect(hand_control.ask_to_stop)
        window.camera_off_requested.emit()
        self.wait(lambda: self.camera.released and hand_control.picture is None)
        window.show_camera("")
        self.assertFalse(window.camera_panel.isVisible())
        window.close()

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
            with patch.object(downloads.urllib.request, "urlopen", return_value=answer):
                with self.assertRaises(ValueError):
                    DOWNLOAD(path)
            self.assertEqual(os.listdir(os.path.dirname(path)), [])

    def test_ring(self):
        from PySide6.QtWidgets import QApplication
        from arvis.window.ui_widgets import PointerRing
        QApplication.instance() or QApplication([])
        ring = PointerRing()
        ring.show_status("Pointing", True)
        self.assertTrue(ring.isVisible())
        ring.show_status("Click!", True)
        ring.grab()
        ring.follow()
        self.assertGreater(ring.flash, 0)
        for text, pointing_on in (("Open palm", True), ("Pointing", False), ("", False)):
            ring.show_status("Pointing", True)
            ring.show_status(text, pointing_on)
            self.assertFalse(ring.isVisible())

    def test_preview(self):
        from PySide6.QtWidgets import QApplication
        from arvis.window.ui_widgets import HandPreview
        app = QApplication.instance() or QApplication([])
        preview = HandPreview()
        preview.show_status("Scrolling up")
        self.assertTrue(preview.isVisible())
        self.assertTrue(app.primaryScreen().geometry().contains(preview.geometry()))
        preview.show_status("")
        self.assertFalse(preview.isVisible())


DOWNLOAD = hand_tracker.download

if __name__ == "__main__":
    unittest.main()
