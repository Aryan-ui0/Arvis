"""Tests for apps, volume, brightness, the clock and shutting down.

Run with: python tests/test_laptop.py
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arvis.control import apps, laptop
from arvis.control import computer_control as control
from arvis.storage import reminders


class AppTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        os.makedirs(os.path.join(folder.name, "Games"))
        for name in ("Discord.lnk", "Games/VLC media player.lnk", "Uninstall VLC.lnk",
                     "OBS Studio.lnk", "Telegram.lnk", "notes.txt"):
            open(os.path.join(folder.name, name), "w").close()
        store = json.dumps([
            {"Name": "Camera", "AppID": "Microsoft.WindowsCamera_8wekyb3d8bbwe!App"},
            {"Name": "A website", "AppID": "https://example.com"},
        ])
        for where, name, value in (
            (apps, "FOLDERS", (folder.name,)), (apps, "_found", {}), (apps, "_found_at", 0.0),
            (apps.subprocess, "run", MagicMock(return_value=MagicMock(stdout=store.encode()))),
            (apps.subprocess, "Popen", MagicMock()),
        ):
            patcher = patch.object(where, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(apps.os, "startfile", create=True)
        self.startfile = patcher.start()
        self.addCleanup(patcher.stop)

    def test_finding(self):
        for said, real in (("discord", "Discord"), ("VLC", "VLC media player"), ("obs", "OBS Studio"),
                           ("camera app", "Camera"), ("tele gram", "Telegram"), ("discrod", "Discord")):
            self.assertEqual(apps.find(said)[0], real, said)
        for said in ("the door", "website", "uninstall vlc", "", "x"):
            self.assertIsNone(apps.find(said), said)
        self.assertIsNone(apps.find("discrod", sure=True))

    def test_opening(self):
        self.assertEqual(control.handle_command("open discord").message, "Opened Discord.")
        self.assertTrue(self.startfile.call_args.args[0].endswith("Discord.lnk"))
        control.handle_command("Open the camera.")
        self.assertIn("shell:AppsFolder", apps.subprocess.Popen.call_args.args[0][1])
        self.assertIsNone(control.handle_command("open the door"))
        self.assertIsNone(control.handle_command("open discord and play music"))

    def test_without_powershell(self):
        apps.subprocess.run.side_effect = OSError
        self.assertEqual(apps.find("discord")[0], "Discord")


class CommandTests(unittest.TestCase):

    def setUp(self):
        self.did = []
        patcher = patch.object(control, "execute_action", lambda name, arguments=None, **_: (
            self.did.append((name, arguments or {})), control.ActionResult(True, "x"))[1])
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_(self, text):
        self.did.clear()
        control.handle_command(text)
        return self.did[0] if self.did else None

    def test_volume_and_brightness(self):
        volume, light = "change_volume", "change_brightness"
        for text, wanted in (
            ("set the volume to 40", (volume, {"direction": "set", "percent": 40})),
            ("Volume fifty percent.", (volume, {"direction": "set", "percent": 50})),
            ("increase the volume to 80%", (volume, {"direction": "set", "percent": 80})),
            ("increase the volume by twenty five", (volume, {"direction": "up", "percent": 25})),
            ("volume down 30", (volume, {"direction": "down", "percent": 30})),
            ("turn it down a little", (volume, {"direction": "down", "percent": 4})),
            ("turn the volume up a lot", (volume, {"direction": "up", "percent": 30})),
            ("make it louder", (volume, {"direction": "up", "percent": 10})),
            ("unmute", (volume, {"direction": "unmute"})),
            ("max volume", (volume, {"direction": "set", "percent": 100})),
            ("dim the screen", (light, {"change": -10})),
            ("make the screen brighter", (light, {"change": 10})),
            ("brightness to seventy", (light, {"level": 70})),
            ("lower the brightness by 20", (light, {"change": -20})),
        ):
            self.assertEqual(self.run_(text), wanted, text)
        for text in ("volume 500", "turn it", "what does volume mean", "lower my expectations"):
            self.assertIsNone(self.run_(text), text)

    def test_laptop(self):
        for text, action in (
            ("lock my laptop", "lock"), ("shut down the laptop", "shut down"),
            ("turn off my computer", "shut down"), ("Turn the PC off.", "shut down"),
            ("restart windows", "restart"), ("put the laptop to sleep", "sleep"),
            ("cancel the shutdown", "cancel"),
        ):
            self.assertEqual(self.run_(text), ("laptop_power", {"action": action}), text)
        for text in ("shut down", "restart", "turn off the lights", "turn off the screen"):
            self.assertIsNone(self.run_(text), text)
        self.assertEqual(self.run_("minimize the window"), ("move_window", {"how": "minimise"}))
        self.assertEqual(self.run_("What's the time?"), ("tell_time", {}))
        self.assertEqual(self.run_("search YouTube for lofi beats"),
                         ("search_youtube", {"query": "lofi beats"}))

    def at(self, text, now):
        with patch.object(control, "datetime") as clock:
            clock.now.return_value = now
            done = self.run_(text)
        return done and (done[1]["at"], done[1]["message"])

    def test_clock(self):
        day = datetime(2031, 5, 6, 15, 0)
        for text, wanted in (
            ("remind me to call mom at 5 pm", ("17:00", "call mom")),
            ("remind me at 5 p.m. to call mom", ("17:00", "call mom")),
            ("remind me to call mom at five pm", ("17:00", "call mom")),
            ("remind me at 7:00 to eat", ("19:00", "eat")),
            ("remind me at 2 to eat", ("02:00", "eat")),
            ("remind me at 18:30 to eat", ("18:30", "eat")),
            ("wake me up at 7", ("07:00", "")),
            ("set an alarm for 6:45 in the evening", ("18:45", "")),
            ("set an alarm for 12 am", ("00:00", "")),
            ("remind me tomorrow at 9 am to pay fees", ("2031-05-07 09:00", "pay fees")),
            ("remind me to pay fees at 9 tomorrow morning", None),
            ("wake me up at 6 tomorrow", ("2031-05-07 06:00", "")),
            ("remind me tomorrow at 9 to pay fees", None),    # the model asks which
            ("remind me at 25 to eat", None), ("remind me at 13 pm to eat", None),
        ):
            self.assertEqual(self.at(text, day), wanted, text)
        self.assertEqual(self.at("remind me at 7 to eat", day.replace(hour=20)), ("07:00", "eat"))
        self.assertEqual(self.at("remind me at 12 to eat", day.replace(hour=9)), ("12:00", "eat"))

    def test_spoken_lengths(self):
        for text, minutes in (("set a timer for twenty five minutes", 25), ("timer five minutes", 5),
                              ("set a timer for half an hour", 30), ("set a timer for an hour", 60),
                              ("remind me in ten minutes to buy one pizza", 10)):
            self.assertAlmostEqual(self.run_(text)[1]["minutes"], minutes, msg=text)
        self.assertEqual(self.did[0][1]["message"], "buy one pizza")


class ActionTests(unittest.TestCase):

    def test_exact_volume(self):
        with patch.object(control, "_press_key") as keys:
            result = control.execute_action("change_volume", {"direction": "set", "percent": 45})
        self.assertEqual([c.kwargs["times"] for c in keys.call_args_list], [50, 22])
        self.assertIn("44 percent", result.message)

    def test_brightness(self):
        with patch.object(laptop, "_powershell", side_effect=["60", ""]) as shell:
            result = control.execute_action("change_brightness", {"change": -90})
        self.assertIn("Brightness = [byte]5}", shell.call_args.args[0])
        self.assertTrue(result.ok)
        with patch.object(laptop, "_powershell", side_effect=OSError("no")):
            self.assertFalse(control.execute_action("change_brightness", {"level": 5}).ok)
        self.assertFalse(control.execute_action("change_brightness", {"level": "5; calc"}).ok)

    def test_another_day(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
                control, "REMINDERS", reminders.Reminders(os.path.join(folder, "r.json"))) as kept:
            when = datetime.now() + timedelta(days=2)
            result = control.execute_action(
                "set_reminder", {"at": f"{when:%Y-%m-%d} 09:00", "message": "pay fees"})
            self.assertTrue(result.ok, result.message)
            self.assertEqual(datetime.fromtimestamp(kept.items[0]["due"]).day, when.day)
            for at in ("2001-01-01 09:00", "2099-01-01 09:00", "soon"):
                self.assertFalse(control.execute_action("set_reminder", {"at": at}).ok, at)

    def test_damaged_reminders_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "r.json")
            with open(path, "w") as file:
                file.write("[{")
            reminders.Reminders(path).add(1, "x")
            self.assertTrue(os.path.exists(path + ".damaged"))


if __name__ == "__main__":
    unittest.main()
