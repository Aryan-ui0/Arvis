"""Tests for recognising the user's voice, with pretend voices.

Run with: python tests/test_voice.py
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import pyaudio  # noqa: F401
except ImportError:
    sys.modules["pyaudio"] = MagicMock(paContinue=0, paInt16=8)

from arvis.storage import arvis_settings
from arvis.voice import arvis_voice as voice
from arvis.voice import voiceprint
from arvis.voice.voiceprint import Practice, Voiceprint

RANDOM = np.random.default_rng(5)
ME, OTHER = np.linalg.qr(RANDOM.normal(size=(256, 2)))[0].T
SOUND = (np.sin(np.arange(32000) / 9) * 8000).astype(np.int16)


def sounds_like(person, alike=0.75):
    """A voice that matches this person about this well."""
    noise = RANDOM.normal(size=256)
    noise -= (noise @ ME) * ME + (noise @ OTHER) * OTHER
    return alike * person + np.sqrt(1 - alike ** 2) * noise / np.linalg.norm(noise)


class Model:
    person, alike, seconds = ME, 0.75, 2.0

    def describe(self, samples):
        if self.seconds < voiceprint.SHORTEST:
            return None, self.seconds
        return sounds_like(self.person, self.alike), self.seconds


class VoiceTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, "data", "voice.npz")
        self.model, self.events, self.said, self.saved = Model(), [], [], {}
        load, save = Voiceprint.load, Voiceprint.save
        for where, name, value in (
            (voiceprint, "PRINT_FILE", self.file), (voiceprint, "VoiceModel", lambda p: self.model),
            (voiceprint, "download", lambda: "model"),
            (Voiceprint, "load", staticmethod(lambda: load(self.file))),
            (Voiceprint, "save", lambda item: save(item, self.file)),
            (voice, "voice_model", self.model), (voice, "known_voice", None),
            (voice, "practice", None), (voice, "forget_until", 0.0), (voice, "active", False),
            (voice, "audio_available", True), (voice, "speech_recognizer", None),
            (voice, "emit_ui_event", lambda name, value="": self.events.append((name, value))),
            (voice, "say", lambda text, question=None: self.said.append(text)),
            (voice, "save_settings", self.saved.update),
            (voice, "get_utterance", lambda *a: SOUND),
        ):
            patcher = patch.object(where, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.dict(voice.SETTINGS, voice_lock=False, voice_strictness=0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def known(self):
        return Voiceprint([sounds_like(ME) for _ in range(20)], [sounds_like(ME) for _ in range(8)])

    def practise(self, limit=60):
        count = 0
        while voice.practice and count < limit:
            voice.run_once()
            count += 1
        return count

    def test_tells_people_apart(self):
        known = self.known()
        for seconds in (0.5, 1, 3):
            self.assertTrue(known.is_user(sounds_like(ME), seconds, now=0)[0])
            self.assertFalse(known.is_user(sounds_like(OTHER), seconds, now=-900)[0])
        borderline = sounds_like(ME, 0.42)
        self.assertGreater(known.needed(3, 10), known.needed(3))
        self.assertGreater(known.needed(3), known.needed(3, -10))
        self.assertGreater(known.needed(3), known.needed(0.5))
        self.assertFalse(known.is_user(borderline, 3, strictness=10, now=9000)[0])

    def test_saving(self):
        self.assertIsNone(Voiceprint.load())
        self.known().save()
        again = Voiceprint.load()
        self.assertEqual((len(again.sentences), len(again.phrases)), (20, 8))
        with open(self.file, "wb") as file:
            np.savez(file, sentences=np.zeros((2, 3)), phrases=np.zeros((0, 256)))
        with self.assertRaises(ValueError):
            Voiceprint.load()

    def test_practice_from_start_to_end(self):
        voice.handle_input("Learn my voice.", typed=True)
        first = json.loads(self.events[-2][1])
        self.assertEqual((first["step"], first["total"]), (1, 30))
        self.assertTrue(voice.active)
        self.assertEqual(self.practise(), 30)
        self.assertEqual(json.loads([v for n, v in self.events if n == "practice"][-1]),
                         {"closed": True})
        self.assertIn("only reply to you", self.said[-1])
        self.assertEqual(self.saved, {"voice_lock": True})
        self.assertEqual(len(Voiceprint.load().sentences), 20)
        self.assertTrue(voice.is_user(SOUND))
        self.model.person = OTHER
        voice.known_voice.last_heard = -1000
        self.assertFalse(voice.is_user(SOUND))
        self.assertIn(("stranger", ""), [(e + ("",))[:2] for e in self.events])
        # Adding more keeps what was learned.
        self.model.person = ME
        voice.handle_input("learn more of my voice", typed=True)
        self.practise()
        self.assertEqual(len(Voiceprint.load().sentences), 40)

    def test_a_voice_that_varies_needs_more(self):
        self.model.alike = 0.4
        practice = Practice(self.model)
        tries = 0
        while not practice.done and tries < 200:
            practice.offer(SOUND)
            tries += 1
        self.assertEqual((practice.at, len(practice.print.sentences)), (40, 30))

    def test_bad_recordings_are_repeated(self):
        practice = Practice(self.model)
        self.model.seconds = 0.6
        self.assertIn("too short", practice.offer(SOUND))
        self.model.seconds = 2.0
        self.assertIn("barely", practice.offer(SOUND // 100))
        self.assertIn("too loud", practice.offer(np.full(32000, 32767, np.int16)))
        self.assertIn("something else", practice.offer(SOUND, lambda s: "and now the news at ten"))
        self.assertEqual(practice.at, 0)
        for _ in range(3):
            text = practice.prompt()["text"].lower().replace(",", "")
            self.assertIsNone(practice.offer(SOUND, lambda s: text))
        self.model.person = OTHER
        self.assertIn("someone else", practice.offer(SOUND))
        self.assertEqual(practice.at, 3)

    def test_cancelling_changes_nothing(self):
        voice.known_voice = before = self.known()
        voice.start_practice()
        for _ in range(5):
            voice.run_once()
        voice.cancel_practice()
        voice.run_once()
        self.assertIsNone(voice.practice)
        self.assertIs(voice.known_voice, before)
        self.assertFalse(os.path.exists(self.file))
        self.assertEqual(self.saved, {})

    def test_silence_ends_practice(self):
        voice.start_practice()
        with patch.object(voice, "get_utterance", lambda *a: None):
            voice.run_once()
            self.assertIsNotNone(voice.practice)
            voice.practice_until = 0
            voice.run_once()
        self.assertIsNone(voice.practice)
        self.assertIn("didn't hear", self.said[-1])

    def test_strangers_are_not_transcribed(self):
        voice.known_voice = self.known()
        voice.SETTINGS["voice_lock"] = True
        voice.active = True
        with patch.object(voice, "transcribe_audio", return_value="hello") as heard, \
                patch.object(voice, "handle_input") as handled:
            self.model.person = OTHER
            voice.run_once()
            heard.assert_not_called()
            handled.assert_not_called()
            self.model.person = ME
            voice.run_once()
            handled.assert_called_once_with("hello")
            # Typing always works.
            self.model.person = OTHER
            voice.typed_command_queue.put("listen to everyone")
            voice.run_once()
            handled.assert_called_with("listen to everyone", typed=True)

    def test_strangers_cannot_wake_it(self):
        voice.known_voice = self.known()
        voice.SETTINGS["voice_lock"] = True
        detector = MagicMock(score=0.9, samples_after=0)
        detector.heard.return_value = True
        with patch.object(voice, "wake_detector", detector), \
                patch.object(voice, "transcribe_audio", return_value="Hey Jarvis"):
            for person, woken in ((OTHER, False), (ME, True)):
                self.model.person = person
                voice.wake_queue.put(bytes(320))
                self.assertEqual(voice.wait_for_wake_word() is not None, woken)

    def test_switching_by_voice(self):
        voice.handle_input("only listen to me", typed=True)
        self.assertIn("don't know your voice", self.said[-1])
        self.assertFalse(voice.SETTINGS["voice_lock"])
        voice.known_voice = self.known()
        voice.known_voice.save()
        for text, on in (("only listen to me", True), ("Listen to everyone.", False),
                         ("only reply to my voice", True), ("turn off voice lock", False)):
            voice.handle_input(text, typed=True)
            self.assertEqual(voice.SETTINGS["voice_lock"], on, text)
        voice.handle_input("forget my voice", typed=True)
        self.assertTrue(os.path.exists(self.file))
        voice.handle_input("forget my voice", typed=True)
        self.assertFalse(os.path.exists(self.file))
        self.assertIsNone(voice.known_voice)

    def test_a_missing_or_broken_voice_does_not_lock_the_user_out(self):
        voice.SETTINGS["voice_lock"] = True
        voice.load_known_voice()
        self.assertEqual(self.events[-1][0], "notice")
        self.assertTrue(voice.is_user(SOUND))
        voice.known_voice = self.known()
        with patch.object(self.model, "describe", side_effect=RuntimeError):
            self.assertTrue(voice.is_user(SOUND))

    def test_windows(self):
        from PySide6.QtWidgets import QApplication
        from arvis.window.ui_settings import SettingsDialog
        from arvis.window.ui_widgets import PracticeDialog
        QApplication.instance() or QApplication([])
        dialog = PracticeDialog()
        dialog.update_step({"loading": True})
        dialog.update_step({**Practice(self.model).prompt(), "problem": "Too short."})
        self.assertIn("Open YouTube", dialog.sentence.text())
        self.assertEqual(dialog.count.text(), "1 OF 30")

        path = os.path.join(os.path.dirname(os.path.dirname(self.file)), "s.json")
        settings = dict(arvis_settings.DEFAULTS)
        window = SettingsDialog(settings, path=path)
        self.assertFalse(window.only_me.isEnabled())  # nothing learned yet
        window.learn = MagicMock()
        window._learn()
        window.learn.assert_called_once()
        self.known().save()
        window = SettingsDialog(settings, path=path)
        window.only_me.setChecked(True)
        window.strict.setValue(8)
        window._save()
        self.assertEqual((settings["voice_lock"], settings["voice_strictness"]), (True, 8))


if __name__ == "__main__":
    unittest.main()
