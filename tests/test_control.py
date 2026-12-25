"""Laptop control tests. Nothing is really opened or closed.

Run from the project folder:  python -m unittest discover tests
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from arvis.control import computer_control as control


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.popen = patch.object(control.subprocess, "Popen").start()
        self.browser = patch.object(control.webbrowser, "open", return_value=True).start()
        self.run_ = patch.object(control.subprocess, "run").start()
        self.run_.return_value = MagicMock(returncode=0)
        self.startfile = patch.object(control.os, "startfile", create=True).start()
        self.keys = patch.object(control, "_press_key").start()
        patch.object(control, "find_chrome", return_value="chrome.exe").start()
        patch.object(control, "find_vscode", return_value="Code.exe").start()
        self.windows = patch.object(control.open_windows, "find", side_effect=lambda name, *_: (
            [7] if name == "chrome" and self.close_test() else [])).start()
        self.close = patch.object(control.open_windows, "close", return_value=True).start()
        self.addCleanup(patch.stopall)

    def close_test(self):
        """Chrome is only open in the tests about closing."""
        return "clos" in self.id() or "confirm" in self.id()

    def url(self):
        return self.browser.call_args.args[0]

    def opened(self):
        return self.popen.call_args.args[0]

    def test_natural_ways_to_open_an_app(self):
        for text in ("open chrome", "Jarvis, open Chrome.", "Hey, Jarvis, open Chrome",
                     "hey jarvis can you open chrome", "open chrome for me please",
                     "Could you please open the Chrome app?", "launch Google Chrome"):
            self.popen.reset_mock()
            result = control.handle_command(text)
            self.assertTrue(result and result.ok, text)
            self.assertEqual(self.opened(), ["chrome.exe"], text)

    def test_other_apps_go_through_windows(self):
        control.handle_command("open the calculator")
        self.startfile.assert_called_once_with("calc.exe")

    def test_missing_app_is_reported(self):
        self.startfile.side_effect = OSError()
        self.assertFalse(control.handle_command("open spotify").ok)

    def test_websites(self):
        for text, url in (
            ("open youtube", "https://www.youtube.com"),
            ("open website youtube", "https://www.youtube.com"),
            ("open my browser", "https://www.google.com"),
            ("open the YouTube website", "https://www.youtube.com"),
            ("open example.com", "https://example.com"),
            ("open website https://example.com/a?b=1", "https://example.com/a?b=1"),
        ):
            control.handle_command(text)
            self.assertEqual(self.url(), url, text)

    def test_websites_use_the_default_browser(self):
        control.handle_command("open youtube")
        self.browser.assert_called_once()
        self.popen.assert_not_called()
        self.browser.return_value = False
        self.assertFalse(control.handle_command("open youtube").ok)

    def test_unsafe_addresses_are_refused(self):
        for site in ("file:///C:/Windows", "javascript:alert(1)", "localhost", "--flag",
                     "ftp://example.com", "192.168.1.1", "a b.com", "http://[", ""):
            self.assertIsNone(control.resolve_website(site), site)

    def test_search_keeps_the_wording(self):
        for text, query in (
            ("search for Python Tips", "Python+Tips"),
            ("also search about cats", "cats"),
            ("google best laptops", "best+laptops"),
            ("search for Jarvis", "Jarvis"),
            ("search for salt and pepper", "salt+and+pepper"),
        ):
            control.handle_command(text)
            self.assertTrue(self.url().endswith("?q=" + query), text)

    def test_unclear_requests_are_left_to_the_model(self):
        for text in ("google is a good company right", "search for cats and open notepad",
                     "open chrome and search for cats", "open a random thing",
                     "close the deal", "start a story about dragons", "how are you",
                     "run me through photosynthesis", "play", ""):
            result = control.handle_command(text)
            if text == "play":
                self.assertTrue(result.ok)
            else:
                self.assertIsNone(result, text)
        self.popen.assert_not_called()
        self.browser.assert_not_called()

    def test_folders(self):
        self.assertTrue(control.handle_command("open my downloads folder").ok)
        self.assertEqual(self.opened(), ["explorer.exe", "shell:Downloads"])

    def test_closing_needs_confirmation(self):
        result = control.handle_command("close chrome")
        self.assertTrue(result.needs_confirmation)
        self.close.assert_not_called()
        name, arguments = result.action
        self.assertEqual(control.execute_action(name, arguments, confirmed=True).message,
                         "Closed chrome.")
        self.close.assert_called_once_with([7])
        self.close.return_value = False
        self.assertIn("still open", control.execute_action(name, arguments, confirmed=True).message)

    def test_model_cannot_confirm_for_the_user(self):
        result = control.execute_action("close_application", {"name": "chrome", "confirmed": True})
        self.assertTrue(result.needs_confirmation)
        self.close.assert_not_called()

    def test_unlisted_actions_and_apps_are_refused(self):
        self.assertFalse(control.execute_action("delete_files", {}).ok)
        with patch.object(control.apps, "installed", return_value={"Discord": "d.lnk"}):
            self.assertFalse(control.execute_action("open_application", {"name": "regedit"}).ok)
        self.assertFalse(control.execute_action("close_application", {"name": "terminal"}, confirmed=True).ok)
        self.close.assert_not_called()
        self.assertFalse(control.execute_action("open_folder", {"bogus": 1}).ok)
        self.run_.assert_not_called()
        self.popen.assert_not_called()

    def test_volume_and_media(self):
        control.handle_command("turn the volume up")
        self.keys.assert_called_with(0xAF, times=5)
        control.execute_action("change_volume", {"direction": "down", "percent": 9999})
        self.keys.assert_called_with(0xAE, times=50)
        control.handle_command("next song")
        self.keys.assert_called_with(0xB0)
        self.assertFalse(control.execute_action("change_volume", {"direction": "up", "percent": "loud"}).ok)

    def test_tools_match_actions(self):
        self.assertEqual({t["function"]["name"] for t in control.TOOLS},
                         set(control.ACTIONS) - control.USER_ONLY - {
                             # Answered without the model.
                             "tell_time", "battery_level", "list_abilities", "search_youtube"})


if __name__ == "__main__":
    unittest.main()
