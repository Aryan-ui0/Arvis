"""Notices when someone is talking, also when they whisper.

Uses the Silero speech detector (https://github.com/snakers4/silero-vad, MIT
licence). The model (2 MB) is downloaded once, and runs on this laptop.
"""

import os

import numpy as np

from arvis import downloads
from arvis.paths import ROOT

MODEL_FILE = os.path.join(ROOT, "arvis_data", "models", "silero_vad.onnx")
SOURCE = ("https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/"
          "src/silero_vad/data/silero_vad.onnx")
CHECKSUM = "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"

RATE = 16000
STEP = 512              # 32 ms, the piece of sound the model wants
CONTEXT = 64
# How sure it must be that speech starts, and that it goes on.
STARTS, GOES_ON = 0.5, 0.15
# Quiet sound is made up to this many times louder first.
LOUDNESS = 2500
MOST_GAIN = 40
FADE = 0.97             # how fast it forgets a loud sound, per step


class SpeechDetector:

    def __init__(self, path=MODEL_FILE):

        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = onnxruntime.InferenceSession(
            path, options, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self.waiting = np.zeros(0, dtype=np.float32)
        self.context = np.zeros(CONTEXT, dtype=np.float32)
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.level = 0.0
        self.talking = False

    def _listen(self, sound):

        loudness = float(np.sqrt(np.mean((sound - sound.mean()) ** 2)))
        self.level = max(loudness, self.level * FADE, 1.0)
        gain = min(max(LOUDNESS / self.level, 1.0), MOST_GAIN)

        sound = np.clip(sound * gain / 32768, -1, 1)
        output, self.state = self.session.run(None, {
            "input": np.concatenate((self.context, sound))[None],
            "state": self.state,
            "sr": np.array(RATE, dtype=np.int64)
        })
        self.context = sound[-CONTEXT:]
        self.talking = float(output[0, 0]) >= (GOES_ON if self.talking else STARTS)

    def is_speech(self, frame):
        """Feed the next bit of int16 sound. Returns whether someone is talking."""

        self.waiting = np.concatenate(
            (self.waiting, np.frombuffer(frame, dtype=np.int16).astype(np.float32)))
        while len(self.waiting) >= STEP:
            self._listen(self.waiting[:STEP])
            self.waiting = self.waiting[STEP:]
        return self.talking


def load():
    return SpeechDetector(downloads.fetch(SOURCE, MODEL_FILE, CHECKSUM))


class Sound(bytes):
    """10 ms of sound that remembers whether someone was talking in it."""

    speech = False


def tag(frame, speech):
    frame = Sound(frame)
    frame.speech = bool(speech)
    return frame


def loud_part(samples, step=160):
    """Keep only what stands out from the background, with 50 ms around it.

    Returns the sound left and the seconds that stood out.
    """

    count = len(samples) // step
    if not count:
        return samples[:0], 0.0
    pieces = samples[:count * step].reshape(count, step)
    energy = np.sqrt(np.mean(pieces.astype(np.float64) ** 2, axis=1))
    quiet, loud = np.percentile(energy, (10, 95))
    talking = energy > quiet + 0.12 * (loud - quiet)
    near = np.convolve(talking, np.ones(11), "same") > 0
    return pieces[near].ravel(), talking.sum() / 100


def is_whisper(samples):
    """Whether speech has no voice tone in it, going by its loudest parts."""

    window, step = 640, 320
    samples, _ = loud_part(np.asarray(samples))
    if len(samples) < window * 4:
        return False
    pieces = np.lib.stride_tricks.sliding_window_view(
        np.asarray(samples, dtype=np.float64), window)[::step]
    pieces = pieces - pieces.mean(axis=1, keepdims=True)
    energy = (pieces ** 2).sum(axis=1)
    pieces = pieces[energy >= np.percentile(energy, 70)] * np.hanning(window)

    # A voice repeats itself 75 to 400 times a second. A whisper is only air.
    power = np.abs(np.fft.rfft(pieces, 2 * window, axis=1)) ** 2
    repeats = np.fft.irfft(power, axis=1)
    shape = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(window), 2 * window)) ** 2)
    lags = np.arange(RATE // 400, RATE // 75)
    tone = (repeats[:, lags] / np.maximum(repeats[:, :1], 1e-9)
            / (shape[lags] / shape[0])).max(axis=1)
    return float(np.mean(tone > 0.6)) < 0.42
