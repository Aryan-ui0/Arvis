"""Tests for hearing quiet voices and whispers, with pretend sound.

Run with: python tests/test_hearing.py
"""

import json
import os
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_voice
from test_voice import ME, OTHER, Model, voice
from arvis.voice import hearing, voiceprint
from arvis.voice.voiceprint import Voiceprint
from arvis.voice.wakephrases import PhraseListener

RANDOM = np.random.default_rng(2)
VOICE = np.zeros(32000)
VOICE[8000:24000] = np.sin(np.cumsum(np.full(16000, 2 * np.pi * 140 / 16000))) * 3000
WHISPER = np.zeros(32000)
WHISPER[8000:24000] = np.diff(RANDOM.normal(size=16001)) * 60
NOISE = RANDOM.normal(size=32000) * 5
VOICE, WHISPER = ((sound + NOISE).astype(np.int16) for sound in (VOICE, WHISPER))


class Detector:
    """Hears anything louder than the background."""

    def is_speech(self, frame):
        return np.abs(np.frombuffer(frame, np.int16).astype(int)).max() > 25


class HearingTests(unittest.TestCase):

    def test_telling_a_whisper_from_a_voice(self):
        self.assertTrue(hearing.is_whisper(WHISPER))
        self.assertFalse(hearing.is_whisper(VOICE))
        self.assertFalse(hearing.is_whisper(VOICE // 30))
        self.assertFalse(hearing.is_whisper(VOICE[:100]))

    def test_quiet_sound_is_made_louder(self):
        given = []

        class Session:
            def run(self, _, inputs):
                given.append(np.abs(inputs["input"]).max())
                return np.array([[0.2 if len(given) > 1 else 0.6]]), inputs["state"]

        with patch("onnxruntime.InferenceSession", lambda *a, **k: Session()):
            detector = hearing.SpeechDetector("model")
        quiet = np.tile([20, -20], 80).astype(np.int16).tobytes()
        heard = [detector.is_speech(quiet) for _ in range(8)]
        self.assertEqual(heard[:3], [False] * 3)   # it needs 32 ms first
        self.assertTrue(all(heard[3:]))            # and goes on more easily
        self.assertAlmostEqual(given[0], 20 * 40 / 32768, places=4)
        loud = np.tile([30000, -30000], 256).astype(np.int16).tobytes()
        detector.is_speech(loud)
        self.assertLessEqual(max(given), 1)

    def hear(self, sound, detector=Detector(), speaking=False, microphone=True, **settings):
        """What is left for the speech model after the microphone side."""
        for box in (voice.audio_queue, voice.wake_queue):
            voice.clear_queue(box)
        with patch.object(voice, "speech_detector", detector), \
                patch.object(voice, "active", True), \
                patch.dict(voice.SETTINGS, {"hear_whispers": True, **settings}):
            callback = voice.create_audio_callback()
            if speaking:
                voice.speaking_event.set()
            if not microphone:
                voice.microphone_enabled.clear()
            try:
                for start in range(0, len(sound), 160):
                    callback(sound[start:start + 160].tobytes(), 160, None, None)
            finally:
                voice.speaking_event.clear()
                voice.microphone_enabled.set()
                voice.interrupt_event.clear()
            return voice.get_utterance()

    def test_whispers_reach_the_speech_model(self):
        heard = self.hear(WHISPER)
        # The whole second, and the moment before it.
        self.assertGreater(len(heard), 16000 + 20 * 160)
        self.assertIsNone(self.hear(NOISE.astype(np.int16)))

    def test_when_whispers_are_ignored(self):
        self.assertIsNone(self.hear(WHISPER, hear_whispers=False))
        self.assertIsNone(self.hear(WHISPER, detector=None))
        self.assertIsNone(self.hear(WHISPER, speaking=True))   # might be ARVIS itself
        self.assertIsNone(self.hear(WHISPER, microphone=False))

    def test_wake_phrases_can_be_whispered(self):
        listener, bursts = PhraseListener(), []
        for start in range(0, 32000, 160):
            frame = WHISPER[start:start + 160].tobytes()
            bursts.append(listener.feed(hearing.tag(frame, 8000 <= start < 24000)))
        self.assertEqual(sum(burst is not None for burst in bursts), 1)

    def test_no_detector_is_not_the_end(self):
        with patch.object(hearing, "load", side_effect=OSError("no internet")), \
                patch.object(voice, "speech_detector", 1):
            voice.load_speech_detector()
            self.assertIsNone(voice.speech_detector)


class WhisperModel(Model):
    """A whisper sounds nothing like the same person's voice."""

    whisper = ME

    def describe(self, samples, whispered=False):
        if whispered:
            return test_voice.sounds_like(self.whisper, 0.8), 2.0
        return (test_voice.sounds_like(ME, 0.1) if hearing.is_whisper(samples)
                else test_voice.sounds_like(self.person)), 2.0


class WhisperLockTests(unittest.TestCase):

    setUp_ = test_voice.VoiceTests.setUp
    known = test_voice.VoiceTests.known
    practise = test_voice.VoiceTests.practise

    def setUp(self):
        self.setUp_()
        self.model = WhisperModel()
        for name, value in (("voice_model", self.model), ("whispers_told", False),
                            ("known_voice", self.known())):
            patcher = patch.object(voice, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        voice.SETTINGS["voice_lock"] = True

    def test_says_how_to_teach_it_once(self):
        self.assertFalse(voice.is_user(WHISPER))
        self.assertFalse(voice.is_user(WHISPER))
        notices = [v for n, *rest in self.events for v in rest if n == "notice"]
        self.assertEqual(len(notices), 1)
        self.assertIn("learn my whisper", notices[0])

    def test_learning_a_whisper(self):
        with patch.object(voice, "get_utterance", lambda *a: VOICE):
            voice.handle_input("Learn my whisper.", typed=True)
            voice.run_once()
        shown = [json.loads(v) for n, *rest in self.events for v in rest if n == "practice"]
        self.assertEqual((shown[-1]["step"], shown[-1]["total"]), (1, len(voiceprint.WHISPERS)))
        self.assertIn("normal voice", shown[-1]["problem"])
        with patch.object(voice, "get_utterance", lambda *a: WHISPER):
            self.assertEqual(self.practise(), len(voiceprint.WHISPERS))
        self.assertIn("know your whisper", self.said[-1])

        saved = Voiceprint.load()
        self.assertEqual((len(saved.sentences), len(saved.whispers)), (20, 8))
        self.assertTrue(voice.is_user(WHISPER))
        self.assertTrue(voice.is_user(VOICE))
        self.model.whisper = self.model.person = OTHER
        voice.known_voice.last_heard = -1000
        self.assertFalse(voice.is_user(WHISPER))
        self.assertFalse(voice.is_user(VOICE))

    def test_voices_saved_before_this(self):
        os.makedirs(os.path.dirname(self.file))
        with open(self.file, "wb") as file:
            np.savez(file, sentences=np.ones((3, 256)), phrases=np.ones((2, 256)))
        self.assertEqual(Voiceprint.load().whispers, [])

    def test_without_a_known_voice(self):
        voice.known_voice = None
        voice.handle_input("learn my whisper", typed=True)
        self.assertIsNone(voice.practice)
        self.assertIn("already hear whispers", self.said[-1])


if __name__ == "__main__":
    unittest.main()
