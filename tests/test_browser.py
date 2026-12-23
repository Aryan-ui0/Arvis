"""Tests for controlling the browser, with a stand-in page.

Run with: python tests/test_browser.py
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import pyaudio  # noqa: F401
except ImportError:
    sys.modules["pyaudio"] = MagicMock(paContinue=0, paInt16=8)

from arvis.control import browser
from arvis.control import computer_control as control
from arvis.control.browser import BUTTON, EDIT, LINK, TEXT

VIEW = (0, 100, 1000, 800)


def element(name, kind, top, left=10, role=None):
    spot = MagicMock(left=left, top=top, right=left + 200, bottom=top + 20)
    return MagicMock(CurrentName=name, CurrentBoundingRectangle=spot), name, kind, spot, role, 0


PAGE = [
    element("Old result", LINK, 20), element("Old result", TEXT, 20, role="heading"),
    element("Home", LINK, 110), element("Sign in", LINK, 110, 300),
    element("Search", EDIT, 110, 600), element("Buy now", BUTTON, 140, 600),
    *(part for i, name in enumerate(("Red shoes", "Blue shoes for running", "How to buy shoes online"))
      for part in (element(name, LINK, 200 + i * 60),
                   element(name, TEXT, 200 + i * 60, role="heading"))),
    element("", LINK, 400), element("Far away", LINK, 5000),
]


class BrowserTests(unittest.TestCase):

    def setUp(self):
        self.clicked, self.pressed, self.typed, self.labels = [], [], [], []
        page = MagicMock(CurrentBoundingRectangle=MagicMock(
            left=VIEW[0], top=VIEW[1], right=VIEW[2], bottom=VIEW[3]))
        self.focused = MagicMock(CurrentControlType=EDIT, CurrentIsPassword=0)
        automation = MagicMock()
        automation.GetFocusedElement.return_value = self.focused
        self.finder = MagicMock(return_value=7)
        for where, name, value in (
            (browser, "_load", lambda: automation), (browser, "_page", lambda a, r: page),
            (browser, "_fetch", lambda a, p: PAGE), (browser.time, "sleep", lambda s: None),
            (browser, "_ability", self.ability), (browser, "show_labels", self.labels.append),
            (browser, "_numbered", []), (browser, "_waiting", None),
            (browser.win, "find_window", self.finder),
            (browser.win, "bring_to_front", MagicMock()),
            (browser.win, "area", lambda w: (0, 0, 1000, 800)),
            (browser.win, "press", lambda programs, *keys: self.pressed.append(keys)),
            (browser.win, "type_text", lambda programs, text: self.typed.append(text)),
            (browser.win, "click", lambda programs, x, y: self.clicked.append((x, y))),
            (browser.win, "scroll", lambda p, x, y, steps: self.pressed.append(steps)),
        ):
            patcher = patch.object(where, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ability(self, item, number, interface):
        return MagicMock(Invoke=lambda: self.clicked.append(item.name)) \
            if number == browser.INVOKE else None

    def do(self, text):
        return control.handle_command(text)

    def test_click_by_position(self):
        for text, name in (("click the third link", "How to buy shoes online"),
                           ("open the 1st result", "Red shoes"),
                           ("Jarvis, click on the second link please", "Blue shoes for running"),
                           ("play the first video", "Red shoes")):
            result = self.do(text)
            self.assertTrue(result.ok, text)
            self.assertEqual(self.clicked[-1], name)
        self.assertFalse(self.do("click the ninth link").ok)
        self.assertEqual(len(self.clicked), 4)

    def test_click_by_words(self):
        for text, name in (("click sign in", "Sign in"), ("click on the home button", "Home"),
                           ("click blue shoes", "Blue shoes for running"),
                           ("click red shoe", "Red shoes"), ("click far away", "Far away")):
            self.assertTrue(self.do(text).ok, text)
            self.assertEqual(self.clicked[-1], name)
        result = self.do("click zebra")
        self.assertFalse(result.ok)
        self.assertIn("show numbers", result.message)

    def test_buying_needs_a_yes(self):
        result = self.do("click buy now")
        self.assertTrue(result.needs_confirmation)
        self.assertEqual(self.clicked, [])
        # The model can't give the yes itself.
        self.assertTrue(control.execute_action(
            "click_item", {"target": "buy now", "confirmed": True}).needs_confirmation)
        name, arguments = result.action
        self.assertTrue(control.execute_action(name, arguments, confirmed=True).ok)
        self.assertEqual(self.clicked, ["Buy now"])
        self.assertFalse(control.execute_action(name, arguments, confirmed=True).ok)

    def test_page_that_changed_before_the_yes(self):
        result = self.do("click buy now")
        with patch.object(browser._waiting.element, "CurrentName", "Delete account"):
            self.assertFalse(control.execute_action(*result.action, confirmed=True).ok)
        self.assertEqual(self.clicked, [])

    def test_numbers(self):
        self.assertIsNone(self.do("number 2"))
        self.assertIn("I found 7", self.do("show numbers").message)
        self.assertEqual(len(self.labels[-1]), 7)
        self.assertFalse(self.do("click 50").ok)
        self.assertTrue(self.do("click 2").ok)
        self.assertEqual(self.clicked, ["Sign in"])
        self.assertEqual(self.labels[-1], [])
        self.do("show numbers")
        self.do("five")
        self.assertEqual(self.clicked[-1], "Red shoes")

    def test_scroll_and_keys(self):
        for text, expected in (("scroll down", -6), ("scroll up a little", 2),
                               ("scroll", -6), ("scroll the page down a lot", -15),
                               ("scroll down more", -6)):
            self.assertTrue(self.do(text).ok, text)
            self.assertEqual(self.pressed[-1], expected, text)
        win = browser.win
        for text, keys in (("scroll to the top", (win.CTRL, win.HOME)),
                           ("go back", (win.ALT, win.LEFT)), ("new tab", (win.CTRL, ord("T"))),
                           ("close this tab", (win.CTRL, ord("W"))),
                           ("next tab", (win.CTRL, win.TAB)), ("refresh the page", (0x74,)),
                           ("press enter", (win.ENTER,))):
            self.assertTrue(self.do(text).ok, text)
            self.assertEqual(self.pressed[-1], keys, text)

    def test_search_and_typing(self):
        self.assertTrue(self.do("search this site for Red Shoes").ok)
        self.assertEqual(self.typed, ["Red Shoes"])
        self.assertEqual(self.pressed[-1], (browser.win.ENTER,))
        self.pressed.clear()
        self.assertTrue(control.execute_action("type_in_page", {"text": "Hello\n\tfriend"}).ok)
        self.assertEqual((self.typed[-1], self.pressed), ("Hello friend", []))

    def test_never_types_outside_a_text_box_or_a_password(self):
        self.focused.CurrentIsPassword = 1
        self.assertIn("password", self.do("type hunter2").message)
        self.assertIn("password", self.do("search this page for x").message)
        self.focused.CurrentIsPassword = 0
        self.focused.CurrentControlType = TEXT
        self.assertIn("Click a text box", self.do("type hello").message)
        self.assertEqual(self.typed, [])

    def test_problems_are_explained(self):
        self.finder.return_value = None
        self.assertIn("open browser", self.do("scroll down").message)
        self.finder.return_value = 7
        with patch.object(browser.win, "bring_to_front", side_effect=browser.win.NotInFront):
            self.assertIn("got in the way", self.do("scroll down").message)
        with patch.dict(control.SETTINGS, browser_control=False):
            self.assertIn("turned off", self.do("scroll down").message)
        self.assertEqual(self.pressed, [])

    def test_only_the_user_can_press_enter(self):
        from arvis.voice import arvis_voice
        self.assertNotIn("press_enter", {t["function"]["name"] for t in control.TOOLS})
        result = arvis_voice.run_tool_call({"name": "press_enter", "arguments": "{}"})
        self.assertFalse(result.ok)
        self.assertFalse(control.execute_action("browser_key", {"action": "enter"}).ok)
        self.assertEqual(self.pressed, [])

    def test_other_commands_still_work(self):
        with patch.object(control, "take_screenshot") as shot, \
                patch.dict(control.ACTIONS, take_screenshot=shot):
            self.do("click a screenshot")
            shot.assert_called_once()
        for text in ("open the first door", "I scrolled past it", "what type of dog is this",
                     "click the first link and open notepad", "type hello and press enter"):
            self.assertIsNone(self.do(text), text)
        self.assertEqual((self.clicked, self.typed), ([], []))

    def test_labels_land_on_the_right_spot(self):
        from PySide6.QtWidgets import QApplication
        from arvis.window.ui_widgets import NumberLabels
        app = QApplication.instance() or QApplication([])
        labels = NumberLabels()
        screen = MagicMock()
        screen.geometry.return_value = app.primaryScreen().geometry()
        screen.devicePixelRatio.return_value = 1.5
        with patch.object(labels, "_screen_at", return_value=screen):
            labels.show_areas([(300, 150, 400, 180)], 5)
        self.assertTrue(labels.isVisible())
        self.assertEqual((labels.spots[0].x(), labels.spots[0].y()), (200, 100))
        labels.grab()
        labels.show_areas([], 5)
        self.assertFalse(labels.isVisible())


if __name__ == "__main__":
    unittest.main()
