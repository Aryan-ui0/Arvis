"""Tests for screenshots, reminders, YouTube, projects, modes and clipboard.

Run from the project folder:  python -m unittest discover tests
"""
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image

from arvis.storage import arvis_settings
from arvis.control import computer_control as control
from arvis.storage.memory import MAX_FACTS, Memory
from arvis.storage.reminders import Reminders, describe_duration, next_time


class ExtrasTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        self.popen = patch.object(control.subprocess, "Popen").start()
        self.browser = patch.object(control.webbrowser, "open", return_value=True).start()
        self.startfile = patch.object(control.os, "startfile", create=True).start()
        self.keys = patch.object(control, "_press_key").start()
        patch.object(control, "find_chrome", return_value="chrome.exe").start()
        patch.object(control, "find_vscode", return_value="Code.exe").start()
        patch.object(control, "pictures_folder", return_value=self.home).start()
        patch.object(control.os.path, "expanduser",
                     lambda p: p.replace("~", self.home, 1)).start()
        self.saved = os.path.join(self.home, "data", "reminders.json")
        self.reminders = Reminders(self.saved)
        patch.object(control, "REMINDERS", self.reminders).start()
        self.memory = Memory(os.path.join(self.home, "data", "memory.json"))
        patch.object(control, "MEMORY", self.memory).start()
        patch.dict(control.SETTINGS, arvis_settings.load_settings("missing.json")).start()
        self.addCleanup(patch.stopall)

    def project(self, *parts, sign=".git"):
        path = os.path.join(self.home, *parts)
        os.makedirs(os.path.join(path, sign))
        return os.path.normpath(path)

    def url(self):
        return self.browser.call_args.args[0]

    def opened(self):
        return self.popen.call_args.args[0]

    # Screenshots

    def test_ways_to_ask_for_a_screenshot(self):
        phrases = ("take a screenshot", "Hey Jarvis, take ss", "take an SS please", "ss",
                   "S.S.", "take a screen shot", "screenshot", "can you take a ss of my screen",
                   "capture the screen")
        with patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (20, 10), "red")) as grab:
            for phrase in phrases:
                time.sleep(0.002)
                result = control.handle_command(phrase)
                self.assertTrue(result and result.ok, phrase)
            grab.assert_called_with(all_screens=True)
        files = os.listdir(control.screenshots_folder())
        self.assertEqual(len(files), len(phrases))
        with Image.open(os.path.join(control.screenshots_folder(), files[0])) as image:
            self.assertEqual(image.size, (20, 10))

    def test_screenshot_failure_is_reported(self):
        with patch("PIL.ImageGrab.grab", side_effect=OSError("locked")):
            self.assertFalse(control.handle_command("take a screenshot").ok)

    def test_open_screenshots_folder(self):
        control.handle_command("open my screenshots folder")
        self.assertEqual(self.opened(), ["explorer.exe", control.screenshots_folder()])

    # Reminders

    def test_spoken_reminders(self):
        for text, minutes, message in (
            ("remind me in 20 minutes to drink water", 20, "Reminder: drink water."),
            ("Remind me to call Mom in 2 hours.", 120, "Reminder: call Mom."),
            ("set a timer for 30 seconds", 0.5, "Time's up. Your timer for 30 seconds is done."),
            ("start a 5-minute timer", 5, "Time's up. Your timer for 5 minutes is done."),
        ):
            self.reminders.items = []
            self.assertTrue(control.handle_command(text).ok, text)
            item = self.reminders.items[0]
            self.assertAlmostEqual(item["due"] - time.time(), minutes * 60, delta=2)
            self.assertEqual(item["message"], message)

    def test_reminders_survive_a_restart(self):
        self.reminders.add(time.time() - 3600, "Reminder: old.")
        self.reminders.add(time.time() + 3600, "Reminder: later.")
        again = Reminders(self.saved)
        due = again.take_due()
        self.assertEqual(len(due), 1)
        self.assertTrue(due[0].startswith("This was due "))
        self.assertEqual(len(Reminders(self.saved).items), 1)

    def test_damaged_reminder_file(self):
        self.reminders.add(1, "x")
        for text in ("{oops", '[{"due": null}]', "5"):
            with open(self.saved, "w") as file:
                file.write(text)
            self.assertEqual(Reminders(self.saved).items, [])

    def test_clock_times(self):
        for clock in ("00:00", "12:30", "23:59"):
            wait = next_time(clock) - time.time()
            self.assertTrue(0 < wait <= 25 * 3600)
        self.assertTrue(control.set_reminder("eat", at="13:05").ok)
        self.assertFalse(control.set_reminder("eat", at="teatime").ok)

    def test_bad_lengths_are_refused(self):
        for minutes in (None, 0, -5, 10 ** 9, float("nan")):
            self.assertFalse(control.set_reminder("x", minutes=minutes).ok)
        self.assertEqual(self.reminders.items, [])

    def test_list_and_cancel(self):
        self.assertFalse(control.handle_command("cancel the timer").ok)
        control.set_reminder("call Mom", minutes=5)
        control.set_reminder("stretch", minutes=9)
        self.assertIn("call Mom", control.list_reminders().message)
        self.assertFalse(control.handle_command("cancel my reminder").ok)
        self.assertTrue(control.cancel_reminder("mom").ok)
        self.assertEqual(len(self.reminders.items), 1)
        self.assertTrue(control.handle_command("cancel all my reminders").ok)
        self.assertEqual(self.reminders.items, [])

    def test_durations(self):
        self.assertEqual(describe_duration(1), "1 minute")
        self.assertEqual(describe_duration(90), "1 hour and 30 minutes")

    # YouTube

    def test_play_on_youtube(self):
        page = b'x"adRenderer":{"videoId":"ADADADADADA"} "videoRenderer":{"videoId":"abc-DEF_123","t'
        with patch.object(control.urllib.request, "urlopen", return_value=io.BytesIO(page)) as get:
            result = control.handle_command("play Believer on YouTube")
        self.assertIn("Believer", result.message)
        self.assertIn("search_query=Believer", get.call_args.args[0].full_url)
        self.assertEqual(self.url(), "https://www.youtube.com/watch?v=abc-DEF_123")

    def test_youtube_falls_back_to_results(self):
        for outcome in ({"side_effect": OSError("offline")}, {"return_value": io.BytesIO(b"new layout")}):
            with patch.object(control.urllib.request, "urlopen", **outcome):
                self.assertTrue(control.play_youtube("a & b").ok)
            self.assertTrue(self.url().endswith("search_query=a+%26+b"))

    # Projects

    def test_open_project(self):
        uniloop = self.project("Desktop", "UniLoop")
        nested = self.project("Documents", "college", "DNN-and-ML-models")
        for text, path in (("open my UniLoop project", uniloop), ("open uni loop project", uniloop),
                           ("open project uniloop", uniloop), ("open the uniloup project", uniloop),
                           ("open my DNN project", nested)):
            self.assertTrue(control.handle_command(text).ok, text)
            self.assertEqual(self.opened(), ["Code.exe", path], text)

    def test_unknown_and_ambiguous_projects(self):
        self.project("Desktop", "Arvis")
        self.project("Documents", "Arvis")
        self.assertIn("more than one", control.open_project("arvis").message)
        self.assertFalse(control.open_project("banana").ok)
        self.assertFalse(control.open_project("!!").ok)
        self.popen.assert_not_called()

    def test_project_nickname(self):
        path = self.project("elsewhere", "my-site")
        control.SETTINGS["projects"] = {"Portfolio": path, "gone": "/nope"}
        self.assertTrue(control.open_project("portfolio").ok)
        self.assertEqual(self.opened(), ["Code.exe", path])
        self.assertFalse(control.open_project("gone").ok)

    # Modes and settings

    def test_study_mode(self):
        for text in ("study mode", "start study mode", "turn on study mode", "Jarvis, study mode on"):
            self.reminders.items = []
            self.popen.reset_mock()
            result = control.handle_command(text)
            self.assertTrue(result and result.ok, text)
            self.assertEqual(self.opened(), ["Code.exe"])
            self.assertEqual(self.url(), "https://leetcode.com")
            self.keys.assert_called_with(0xAE, times=10)
            self.assertEqual(self.reminders.items[0]["message"],
                             "Your study session is over. Take a break.")

    def test_mode_can_only_use_listed_apps(self):
        control.SETTINGS["modes"] = {"bad": {"apps": "regedit", "minutes": -1}}
        self.assertFalse(control.start_mode("bad").ok)
        self.startfile.assert_not_called()
        self.assertEqual(self.reminders.items, [])

    def test_custom_wake_phrases(self):
        path = os.path.join(self.home, "s.json")
        with open(path, "w") as file:
            json.dump({"wake_phrases": {"rise and shine": "Morning!", "bad": 5, " ": "x"}}, file)
        self.assertEqual(arvis_settings.load_settings(path)["wake_phrases"],
                         {"rise and shine": "Morning!"})

    def test_settings_file(self):
        path = os.path.join(self.home, "s.json")
        example = os.path.join(arvis_settings.ROOT, "arvis_settings.example.json")
        self.assertIn("chill", arvis_settings.load_settings(example)["modes"])
        for text in ("{oops", "[]", '{"modes": 5}'):
            with open(path, "w") as file:
                file.write(text)
            self.assertIn("study", arvis_settings.load_settings(path)["modes"])
        with open(path, "w", encoding="utf-8-sig") as file:
            json.dump({"modes": {"Gym": {}}}, file)
        self.assertEqual(list(arvis_settings.load_settings(path)["modes"]), ["gym"])

    # Memory

    def test_remember_and_forget(self):
        for text, fact in (("remember that I like tea", "I like tea"),
                           ("Remember my project is called Arvis.", "my project is called Arvis")):
            self.assertTrue(control.handle_command(text).ok)
            self.assertEqual(self.memory.facts[-1]["fact"], fact)
        control.remember_fact("I LIKE TEA")
        self.assertEqual(len(Memory(self.memory.path).facts), 2)
        self.assertIn("I like tea", control.handle_command("what do you remember about me").message)
        self.assertFalse(control.forget_fact("coffee").ok)
        self.assertFalse(control.forget_fact("").ok)
        self.assertTrue(control.forget_fact("tea").ok)
        self.assertEqual(len(self.memory.facts), 1)

    def test_not_mistaken_for_memory(self):
        for text in ("remember to call mom", "do you remember that movie", "forget it",
                     "remember when we met"):
            self.assertIsNone(control.handle_command(text), text)

    def test_secrets_and_limits(self):
        for fact in ("my password is hunter2", "my ATM PIN is 1234", "gsk_abcdefghijklmnop",
                     "x" * 500, ""):
            self.assertFalse(control.remember_fact(fact).ok, fact)
        for number in range(MAX_FACTS + 3):
            control.remember_fact(f"fact {number}")
        self.assertEqual(len(self.memory.facts), MAX_FACTS)

    def test_damaged_memory_is_kept_aside(self):
        self.memory.add("x")
        with open(self.memory.path, "w") as file:
            file.write("{oops")
        self.assertEqual(Memory(self.memory.path).facts, [])
        self.assertTrue(os.path.exists(self.memory.path + ".damaged"))

    # Looking at the screen

    def test_screen_questions(self):
        for text in ("what's this error", "What\u2019s this error?", "look at my screen",
                     "what's on my screen", "explain the code on my screen", "what am I looking at"):
            self.assertTrue(control.LOOK.fullmatch(control.clean_phrase(text).lower()), text)
        for text in ("open notepad on my screen", "take a ss of my screen", "what's the time"):
            self.assertFalse(control.LOOK.fullmatch(text), text)

    def test_window_returns_even_if_capture_fails(self):
        with patch.object(control, "before_look") as before, patch.object(control, "after_look") as after, \
                patch("PIL.ImageGrab.grab", side_effect=OSError()):
            self.assertFalse(control.look_at_screen().ok)
        before.assert_called_once()
        after.assert_called_once()

    def test_wake_word_downloads_are_checked(self):
        from arvis.voice import wakeword
        with patch.object(wakeword.urllib.request, "urlopen", return_value=io.BytesIO(b"bad")):
            with self.assertRaises(ValueError):
                wakeword.get_model("embedding_model.onnx", self.home)
        self.assertEqual(os.listdir(self.home), [])

    def test_speech_model_download(self):
        from arvis.voice import speech
        folder = os.path.join(self.home, "models", "parakeet")
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:bz2") as tar:
            for name in [f"model/{n}" for n in speech.FILES] + ["../../escape.txt"]:
                info = tarfile.TarInfo(name)
                info.size = 2
                tar.addfile(info, io.BytesIO(b"ok"))
        data = packed.getvalue()

        def get(*args, **kwargs):
            reply = io.BytesIO(data)
            reply.headers = {"Content-Length": str(len(data))}
            return reply

        with patch.object(speech.urllib.request, "urlopen", get):
            with self.assertRaises(ValueError):  # wrong checksum
                speech.download(folder, report=lambda text: None)
            self.assertEqual(os.listdir(os.path.dirname(folder)), [])
            with patch.object(speech, "CHECKSUM", hashlib.sha256(data).hexdigest()):
                speech.download(folder, report=lambda text: None)
        self.assertTrue(speech.is_downloaded(folder))
        self.assertEqual(sorted(os.listdir(folder)), sorted(speech.FILES))
        self.assertEqual(os.listdir(os.path.dirname(folder)), ["parakeet"])

    def test_speech_model_can_live_on_another_drive(self):
        from arvis.voice import speech
        old = os.path.join(self.home, "arvis", speech.MODEL_NAME)
        chosen = os.path.join(self.home, "other drive")
        quiet = lambda text: None
        with patch.object(speech, "MODEL_FOLDER", old):
            self.assertEqual(speech.choose_folder("  ", quiet), old)
            new = speech.choose_folder(chosen, quiet)
            self.assertEqual(new, os.path.join(chosen, speech.MODEL_NAME))
            os.makedirs(old)
            for name in speech.FILES:
                with open(os.path.join(old, name), "w") as file:
                    file.write("model")
            with patch.object(speech.shutil, "copytree", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    speech.choose_folder(chosen, quiet)
            self.assertTrue(speech.is_downloaded(old))  # nothing lost
            speech.choose_folder(chosen, quiet)
            self.assertTrue(speech.is_downloaded(new))
            self.assertFalse(os.path.exists(old))
            self.assertEqual(speech.choose_folder(chosen, quiet), new)
            self.assertEqual(os.listdir(chosen), [speech.MODEL_NAME])
            blocked = os.path.join(self.home, "file")
            open(blocked, "w").close()
            with self.assertRaises(OSError):
                speech.choose_folder(os.path.join(blocked, "x"), quiet)

    # Clipboard

    def test_clipboard(self):
        with patch("pyperclip.paste") as paste:
            paste.return_value = "def f(): pass\npassword = get_password()\nfor key in keys:"
            self.assertIn("def f", control.read_clipboard().private_text)
            paste.return_value = "z" * 9000
            self.assertLess(len(control.read_clipboard().private_text), 4100)
            for secret in ("", "GROQ_API_KEY=gsk_abcdefghijklmnop", 'password = "hunter2hunter"',
                           "DB_PASSWORD=correcthorse", "-----BEGIN RSA PRIVATE KEY-----",
                           "ghp_abcdefghijklmnop"):
                paste.return_value = secret
                result = control.read_clipboard()
                self.assertFalse(result.ok or result.private_text, secret)


if __name__ == "__main__":
    unittest.main()
