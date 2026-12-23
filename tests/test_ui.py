"""Tests for the window. Run with: python tests/test_ui.py"""

import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from arvis.storage import arvis_settings
from arvis.window import arvis_ui
from arvis.control import computer_control as control
from arvis.storage.memory import Memory
from arvis.storage.reminders import Reminders
from arvis.window.ui_settings import SettingsDialog
from arvis.window.ui_widgets import ChatBubble, ListRow

app = QApplication.instance() or QApplication([])


class WindowTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        for name, value in (
            ("REMINDERS", Reminders(os.path.join(self.home, "r", "r.json"))),
            ("MEMORY", Memory(os.path.join(self.home, "m", "m.json"))),
            ("pictures_folder", lambda: self.home),
        ):
            patcher = patch.object(control, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.window = arvis_ui.MainWindow()
        self.window.show()
        self.addCleanup(self.window.close)
        self.sent = []
        self.window.user_message.connect(self.sent.append)

    def button(self, text):
        return next(b for b in self.window.findChildren(QPushButton) if b.text() == text)

    def bubbles(self):
        app.sendPostedEvents(None, 52)  # really delete what was removed
        return [b.body.toPlainText() for b in self.window.findChildren(ChatBubble)]

    def test_long_messages_are_shown_in_full(self):
        for text in ("word " * 120, "https://example.com/" + "a" * 300, "one\ntwo\n\nthree", "ok"):
            self.window.add_arvis_reply(text)
            app.processEvents()
            bubble = self.window.findChildren(ChatBubble)[-1]
            body = bubble.body
            self.assertLess(bubble.height(), body.height() + 50)
            self.assertGreaterEqual(body.height(), body.document().size().height())
            self.assertLessEqual(body.document().idealWidth(), body.width() + 1)
            self.assertLessEqual(
                body.parentWidget().width(), self.window.chat_scroll.viewport().width())

    def test_messages_are_plain_text(self):
        self.window.add_arvis_reply("<b>hi</b> <img src='x'>")
        self.assertIn("<b>hi</b> <img src='x'>", self.bubbles())

    def test_typing_quick_actions_and_history(self):
        self.window.input.setText("hello")
        QTest.keyClick(self.window.input, Qt.Key.Key_Return)
        self.button("Screenshot").click()
        self.assertEqual(self.sent, ["hello", "take a screenshot"])
        QTest.keyClick(self.window.input, Qt.Key.Key_Up)
        self.assertEqual(self.window.input.text(), "hello")
        QTest.keyClick(self.window.input, Qt.Key.Key_Down)
        self.assertEqual(self.window.input.text(), "")
        self.button("Clear").click()
        self.assertEqual(self.bubbles(), [])

    def test_orb_does_what_the_state_calls_for(self):
        woken, stopped, microphone = [], [], []
        self.window.wake_requested.connect(lambda: woken.append(1))
        self.window.stop_requested.connect(lambda: stopped.append(1))
        self.window.microphone_requested.connect(microphone.append)
        for state in ("DEAFENED", "LISTENING", "THINKING", "SPEAKING", "TEXT ONLY"):
            self.window.set_state(state)
            QTest.mouseClick(self.window.orb, Qt.MouseButton.LeftButton)
        self.assertEqual((len(woken), len(stopped)), (2, 2))
        self.window.toggle_microphone()
        self.window.set_state("MIC OFF")
        QTest.mouseClick(self.window.orb, Qt.MouseButton.LeftButton)
        self.assertEqual(microphone, [False, True])

    def test_reminders_and_memory_can_be_removed(self):
        control.REMINDERS.add(time.time() + 90, "drink water")
        control.REMINDERS.add(time.time() + 900, "stretch")
        control.MEMORY.add("I like Python")
        self.window.refresh_panels()
        self.window.shown["reminders"][0][1].findChild(QPushButton).click()
        self.window.shown["memory"][0][1].findChild(QPushButton).click()
        app.processEvents()
        self.assertEqual([r["message"] for r in control.REMINDERS.items], ["stretch"])
        self.assertEqual(control.MEMORY.facts, [])
        self.assertEqual(len(self.window.shown["reminders"]), 1)

    def test_screenshots(self):
        opened = []
        with patch.object(arvis_ui.QDesktopServices, "openUrl",
                          side_effect=lambda url: opened.append(url.toLocalFile())):
            self.button("Open folder").click()
            folder = control.screenshots_folder()
            self.assertTrue(os.path.isdir(folder))
            for i in range(8):
                image = QImage(400, 300, QImage.Format.Format_RGB32)
                image.fill(QColor("red"))
                path = os.path.join(folder, f"{i}.png")
                image.save(path)
                os.utime(path, (1000 + i, 1000 + i))
            self.window.refresh_shots()
            deadline = time.time() + 5
            while len(self.window.thumbnails) < 6 and time.time() < deadline:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(len(self.window.thumbnails), 6)
            self.window.shot_buttons[0].click()
        self.assertEqual([os.path.basename(p) for p in opened], ["ARVIS Screenshots", "7.png"])

    def test_countdown(self):
        with patch.object(arvis_ui.time, "time", return_value=0):
            self.assertEqual([arvis_ui.countdown(s) for s in (-5, 65, 3700, 90000)],
                             ["in 0:00", "in 1:05", "in 1h 01m", "in 1d 1h"])

    def test_whole_window_fits_the_smallest_size(self):
        self.window.resize(self.window.minimumSize())
        app.processEvents()
        self.assertEqual(self.window.size(), self.window.minimumSize())
        for button in self.window.findChildren(QPushButton):
            if button.objectName() == "chip":
                needed = button.fontMetrics().horizontalAdvance(button.text())
                self.assertLessEqual(needed, button.width() - 8, button.text())

    # Settings window

    def dialog(self, text='{"projects": {"a": "D:/a"}, "wake_threshold": 0.15}'):
        self.path = os.path.join(self.home, "s.json")
        with open(self.path, "w") as file:
            file.write(text)
        self.settings = arvis_settings.load_settings(self.path)
        return SettingsDialog(self.settings, self.window, self.path)

    def test_settings_save_only_what_changed(self):
        dialog = self.dialog()
        dialog.speed.setValue(12)
        dialog._save()
        with open(self.path) as file:
            self.assertEqual(json.load(file), {
                "projects": {"a": "D:/a"}, "wake_threshold": 0.15, "voice_speed": 12})
        self.assertEqual(self.settings["voice_speed"], 12)

    def test_cancel_after_hearing_a_voice(self):
        dialog = self.dialog()
        before = dict(self.settings)
        dialog.voice.setCurrentIndex(3)
        dialog._hear()
        self.assertEqual(self.settings["voice"], "en-GB-SoniaNeural")
        dialog.reject()
        self.assertEqual(self.settings, before)

    def test_a_broken_settings_file_is_not_overwritten(self):
        dialog = self.dialog('{"voice": ')
        dialog.speed.setValue(12)
        dialog._save()
        self.assertIn("typing mistake", dialog.message.text())
        with open(self.path) as file:
            self.assertEqual(file.read(), '{"voice": ')


if __name__ == "__main__":
    unittest.main()
