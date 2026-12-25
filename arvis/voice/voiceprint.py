"""Recognises the user's voice, on this laptop.

A model turns a piece of speech into 256 numbers that describe who is talking.
ARVIS keeps those numbers for the practice sentences, never the recordings.

This keeps the TV and other people from giving commands. It is not a lock: a
good recording of the user could fool it.

The model is WeSpeaker's ResNet34, trained on VoxCeleb (licence CC BY 4.0).
"""

import os
import re
import time
from difflib import SequenceMatcher

import numpy as np
import webrtcvad

from arvis import downloads
from arvis.paths import ROOT
from arvis.voice import hearing

MODEL_FILE = os.path.join(ROOT, "arvis_data", "models", "voice_resnet34.onnx")
SOURCE = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
          "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx")
CHECKSUM = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
PRINT_FILE = os.path.join(ROOT, "arvis_data", "voiceprint.npz")

RATE = 16000
WINDOW, STEP, FFT, MELS = 400, 160, 512, 80
LONGEST = 8 * RATE
SHORTEST = 0.3         # seconds of speech; less says nothing about who it is
SHORT = 1.2            # up to here, the practised short phrases count too

# How alike two pieces of speech must be, by how many seconds were spoken.
# Other people score about 0.1, and the user usually 0.5 or more.
LENGTHS = (0.6, 1.2, 2.0)
NEEDED = (0.28, 0.36, 0.40)
LOWEST, HIGHEST = 0.16, 0.5
# Whispers sound more alike, so they are only compared with the user's own
# whispers, and have to match those better.
WHISPER_NEEDED = (0.40, 0.46, 0.52)
WHISPER_LOWEST = 0.30
JUST_HEARD = 20        # seconds: the user is probably still the one talking
JUST_HEARD_BONUS = 0.05


def download(path=MODEL_FILE):
    return downloads.fetch(SOURCE, path, CHECKSUM)


def exists():
    return os.path.isfile(PRINT_FILE)


def _filters():
    """Triangular filters, spaced the way people hear pitch."""
    def mel(hz):
        return 1127 * np.log(1 + np.asarray(hz) / 700)
    edges = np.linspace(mel(20), mel(RATE / 2), MELS + 2)
    spots = mel(np.arange(FFT // 2) * RATE / FFT)
    gap = edges[1] - edges[0]
    return np.stack([
        np.clip(np.minimum(spots - edges[i], edges[i + 2] - spots) / gap, 0, None)
        for i in range(MELS)
    ], axis=1)


_FILTERS = _filters()
_HAMMING = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(WINDOW) / (WINDOW - 1))


def features(samples):
    """The same sound features the model was trained on (Kaldi's fbank)."""
    samples = samples.astype(np.float64)
    count = 1 + (len(samples) - WINDOW) // STEP
    frames = samples[np.arange(WINDOW) + STEP * np.arange(count)[:, None]]
    frames = frames - frames.mean(1, keepdims=True)
    before = np.concatenate([frames[:, :1], frames[:, :-1]], axis=1)
    power = np.abs(np.fft.rfft((frames - 0.97 * before) * _HAMMING, FFT)[:, :-1]) ** 2
    result = np.log(np.maximum(power @ _FILTERS, 1.19e-7)).astype(np.float32)
    return result - result.mean(0)


def only_speech(samples):
    """Cut out the silence. Returns the sound left and the seconds of speech."""
    vad = webrtcvad.Vad(2)
    count = len(samples) // STEP
    talking = np.array([
        vad.is_speech(samples[i * STEP:(i + 1) * STEP].tobytes(), RATE)
        for i in range(count)
    ], dtype=bool)
    if not talking.any():
        return samples[:0], 0.0
    near = np.convolve(talking, np.ones(11), "same") > 0  # keeps 50 ms around it
    return samples[:count * STEP].reshape(count, STEP)[near].ravel(), talking.sum() / 100


def _unit(vector):
    return vector / max(float(np.linalg.norm(vector)), 1e-9)


class VoiceModel:

    def __init__(self, path=MODEL_FILE):
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = onnxruntime.InferenceSession(
            path, options, providers=["CPUExecutionProvider"])

    def describe(self, samples, whispered=False):
        """Returns (256 numbers, seconds of speech), or (None, seconds)."""
        cut = hearing.loud_part if whispered else only_speech
        speech, seconds = cut(np.asarray(samples, dtype=np.int16))
        if seconds < SHORTEST or len(speech) < WINDOW:
            return None, seconds
        found = self.session.run(None, {"feats": features(speech[:LONGEST])[None]})[0][0]
        return _unit(found), seconds


class Voiceprint:
    """What the user sounds like, from their practice sentences."""

    def __init__(self, sentences=(), phrases=(), whispers=()):
        self.sentences = [np.asarray(item, dtype=np.float32) for item in sentences]
        self.phrases = [np.asarray(item, dtype=np.float32) for item in phrases]
        self.whispers = [np.asarray(item, dtype=np.float32) for item in whispers]
        self.last_heard = -1000.0

    @classmethod
    def load(cls, path=PRINT_FILE):
        """Returns None if there isn't one."""
        try:
            with np.load(path, allow_pickle=False) as saved:
                sentences, phrases = saved["sentences"], saved["phrases"]
                # Voices saved by an older ARVIS don't have any.
                whispers = saved["whispers"] if "whispers" in saved else ()
        except FileNotFoundError:
            return None
        if sentences.ndim != 2 or not len(sentences) or sentences.shape[1] != 256:
            raise ValueError("the saved voice is damaged")
        return cls(sentences, phrases, whispers)

    def save(self, path=PRINT_FILE):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "wb") as file:
            np.savez(file, sentences=np.array(self.sentences),
                     phrases=np.array(self.phrases).reshape(-1, 256),
                     whispers=np.array(self.whispers).reshape(-1, 256))
        os.replace(path + ".tmp", path)

    def score(self, voice, seconds):
        general = float(_unit(sum(self.sentences)) @ voice)
        if seconds >= SHORT or not self.phrases:
            return general
        return (general + float(_unit(sum(self.phrases)) @ voice)) / 2

    def steadiness(self, items=None):
        """How alike the user's own sentences are: the score nearly all reach."""
        items = self.sentences if items is None else items
        if len(items) < 3:
            return 0.0
        total = sum(items)
        return float(np.percentile([_unit(total - item) @ item for item in items], 10))

    def needed(self, seconds, strictness=0):
        needed = float(np.interp(seconds, LENGTHS, NEEDED))
        # Some microphones make everyone score lower, the user included.
        needed = min(needed, 0.8 * self.steadiness())
        return min(HIGHEST, max(LOWEST, needed + strictness / 100))

    def is_whispering_user(self, voice, seconds, strictness=0, now=None):
        """The same as is_user, for a whisper."""
        if not self.whispers:
            return False, 0.0, 1.0
        score = float(_unit(sum(self.whispers)) @ voice)
        needed = min(float(np.interp(seconds, LENGTHS, WHISPER_NEEDED)),
                     0.8 * self.steadiness(self.whispers))
        needed = max(WHISPER_LOWEST, needed + strictness / 100)
        if score >= needed:
            self.last_heard = time.monotonic() if now is None else now
        return score >= needed, score, needed

    def is_user(self, voice, seconds, strictness=0, now=None):
        """Returns (whether it is the user, the score, the score needed)."""
        now = time.monotonic() if now is None else now
        score, needed = self.score(voice, seconds), self.needed(seconds, strictness)
        if now - self.last_heard < JUST_HEARD:
            needed -= JUST_HEARD_BONUS
        if score >= needed:
            self.last_heard = now
        return score >= needed, score, needed


# ==================================================
# PRACTICE
# ==================================================

NORMAL = "Talk the way you normally do."
FAR = "Now lean back, a bit further from the laptop."
QUIET = "Now a little quieter, like late at night."
FAST = "Now quickly, like when you're in a hurry."
AGAIN = "A few extra ones, because your voice varied a lot."

SENTENCES = (
    (NORMAL, "Open YouTube and play some music for me."),
    (NORMAL, "What is the weather going to be like tomorrow?"),
    (NORMAL, "Remind me to call my friend in twenty minutes."),
    (NORMAL, "Scroll down and click on the third link."),
    (NORMAL, "Take a screenshot and open the downloads folder."),
    (NORMAL, "Yesterday I walked to the shop and bought fresh oranges."),
    (NORMAL, "The quick brown fox jumps over the lazy dog."),
    (NORMAL, "Tell me something interesting about space and planets."),
    (FAR, "Turn the volume down and close the other tabs."),
    (FAR, "Search for good laptops under fifty thousand rupees."),
    (FAR, "Five big boxes were standing next to the old garage."),
    (FAR, "Go to the next tab and then scroll to the top."),
    (QUIET, "Set a timer for ten minutes and pause the song."),
    (QUIET, "She usually reads a chapter before going to sleep."),
    (QUIET, "Can you explain the error on my screen?"),
    (QUIET, "My favourite subject at school was always science."),
    (FAST, "Start study mode and open my project."),
    (FAST, "What time does the match begin this evening?"),
    (FAST, "Please check if my battery needs charging."),
    (FAST, "Thank you, that is everything I need for now."),
)
PHRASES = (
    (NORMAL, "Hey Jarvis"), (NORMAL, "Hey Jarvis"), (NORMAL, "Yes, do it"),
    (NORMAL, "Scroll down"), (FAR, "Hey Jarvis"), (FAR, "Stop"), (FAR, "Next tab"),
    (QUIET, "Hey Jarvis"), (QUIET, "Go back"), (FAST, "Hey Jarvis"),
)
WHISPER = "Whisper this one."
WHISPERS = tuple((WHISPER, text) for text in (
    "Hey Jarvis, open YouTube for me.",
    "What time is it right now?",
    "Turn the volume down and pause the song.",
    "Set an alarm for seven in the morning.",
    "Scroll down and click on the first link.",
    "Take a screenshot and close this tab.",
    "Hey Jarvis, tell me a story about space.",
    "Please search for the best places to visit.",
))
EXTRA = (
    (AGAIN, "The train to the city leaves early every morning."),
    (AGAIN, "Open my code and show me what I worked on last."),
    (AGAIN, "We should try the new restaurant near the station."),
    (AGAIN, "Play the first video and turn the volume up."),
    (AGAIN, "It rained all night, but the sun is shining now."),
    (AGAIN, "Write down that I have an exam next Friday."),
    (AGAIN, "How many people live in the biggest city in the world?"),
    (AGAIN, "Close this tab and take me back to my email."),
    (AGAIN, "A little bird was singing outside my window."),
    (AGAIN, "Look up the latest news about technology."),
)
STEADY_ENOUGH = 0.45
DIFFERENT_PERSON = 0.2


def _words(text):
    return re.findall(r"[a-z]+", text.lower())


def was_read(wanted, heard):
    """Whether the sentence was read, going by the speech model's text."""
    return SequenceMatcher(None, _words(wanted), _words(heard)).ratio() >= 0.5


class Practice:
    """Goes through the sentences, and says why when one has to be repeated."""

    def __init__(self, model, known=None, whispers=False):
        self.model = model
        self.whispers = whispers
        if whispers:
            self.print = Voiceprint(known.sentences, known.phrases)
            self.steps = [(note, text, True) for note, text in WHISPERS]
            self.extra = []
            self.at = 0
            return
        self.print = Voiceprint(
            known.sentences, known.phrases, known.whispers) if known else Voiceprint()
        self.steps = [(note, text, True) for note, text in SENTENCES]
        self.steps += [(note, text, False) for note, text in PHRASES]
        self.extra = [(note, text, True) for note, text in EXTRA]
        self.at = 0

    @property
    def done(self):
        return self.at >= len(self.steps)

    def prompt(self):
        note, text, _ = self.steps[self.at]
        return {"step": self.at + 1, "total": len(self.steps), "note": note, "text": text}

    def offer(self, samples, transcribe=None):
        """Use one recording. Returns None if it was good, or what was wrong."""

        if self.whispers:
            return self._offer_whisper(samples, transcribe)

        _, wanted, long = self.steps[self.at]
        loudest = int(np.abs(samples.astype(np.int32)).max()) if len(samples) else 0
        voice, seconds = self.model.describe(samples)

        if voice is None or seconds < (1.0 if long else SHORTEST):
            return "That was too short. Read all of it."
        if loudest < 600:
            return "I can barely hear you. Speak up or come closer."
        if np.mean(np.abs(samples.astype(np.int32)) > 32000) > 0.005:
            return "That was too loud. Move back a little."
        # Short phrases are often written wrong, so only sentences are checked.
        if long and transcribe and not was_read(wanted, transcribe(samples)):
            return "I heard something else. Read the sentence once more."
        if len(self.print.sentences) >= 3:
            alike = float(_unit(sum(self.print.sentences)) @ voice)
            if alike < (DIFFERENT_PERSON if long else DIFFERENT_PERSON / 2):
                return "That sounded different. Is someone else talking? Try again."

        (self.print.sentences if long else self.print.phrases).append(voice)
        self.at += 1
        if self.done and self.extra and self.print.steadiness() < STEADY_ENOUGH:
            self.steps += self.extra[:5]
            del self.extra[:5]
        return None

    def _offer_whisper(self, samples, transcribe):

        if not hearing.is_whisper(samples):
            return "That was your normal voice. Whisper it."
        voice, seconds = self.model.describe(samples, True)
        if voice is None or seconds < 0.6:
            return "That was too short. Whisper all of it."
        if transcribe and not was_read(self.steps[self.at][1], transcribe(samples)):
            return "I heard something else. Whisper it once more."
        self.print.whispers.append(voice)
        self.at += 1
        return None
