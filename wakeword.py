"""Hears "Hey Jarvis" on this laptop, without sending any sound online.

Uses the openWakeWord "hey jarvis" model by David Scripka
(https://github.com/dscripka/openWakeWord, model licence CC BY-NC-SA 4.0).
The model files (4 MB) are downloaded once, the first time ARVIS starts.
"""

import hashlib
import os
import urllib.request

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FOLDER = os.path.join(HERE, "arvis_data", "models")
SOURCE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"

# File name and SHA-256, so a damaged or altered download is never used.
MODELS = {
    "melspectrogram.onnx":
        "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f",
    "embedding_model.onnx":
        "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f",
    "hey_jarvis_v0.1.onnx":
        "94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb",
}

CHUNK = 1280        # 80 ms at 16 kHz, the step the model was trained with
OVERLAP = 480       # extra samples needed to join two chunks smoothly
SPECTRUM_FRAMES = 76
FEATURES = 16


def _is_valid(data, checksum):
    return hashlib.sha256(data).hexdigest() == checksum


def get_model(name, folder=MODEL_FOLDER):
    """Return the model's bytes, downloading the file if needed."""

    path = os.path.join(folder, name)

    try:
        with open(path, "rb") as file:
            data = file.read()
        if _is_valid(data, MODELS[name]):
            return data
    except FileNotFoundError:
        pass

    print(f"Downloading {name}...")
    with urllib.request.urlopen(SOURCE + name, timeout=20) as response:
        data = response.read(10_000_000)

    if not _is_valid(data, MODELS[name]):
        raise ValueError(f"{name} did not download correctly")

    os.makedirs(folder, exist_ok=True)
    with open(path + ".tmp", "wb") as file:
        file.write(data)
    os.replace(path + ".tmp", path)
    return data


class WakeWordDetector:

    def __init__(self, threshold=0.2, folder=MODEL_FOLDER):

        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1

        self.spectrum_model, self.feature_model, self.wake_model = (
            onnxruntime.InferenceSession(
                get_model(name, folder), options, providers=["CPUExecutionProvider"]
            )
            for name in MODELS
        )
        self.threshold = threshold
        self.score = 0.0  # how sure the last heard() was, from 0 to 1
        # How many samples came after the wake word in the last heard().
        self.samples_after = 0

        # The state after two seconds of silence, reused by every reset().
        self._clear()
        for _ in range(25):
            self._score(np.zeros(CHUNK, dtype=np.int16))
        self._quiet = (self.tail, self.spectrum, self.features)
        self.reset()

    def _clear(self):
        self.pending = np.zeros(0, dtype=np.int16)
        self.tail = np.zeros(OVERLAP, dtype=np.int16)
        self.spectrum = np.ones((SPECTRUM_FRAMES, 32), dtype=np.float32)
        self.features = np.zeros((FEATURES, 96), dtype=np.float32)

    def reset(self):
        self.pending = np.zeros(0, dtype=np.int16)
        self.tail, self.spectrum, self.features = self._quiet

    def _score(self, chunk):

        samples = np.concatenate((self.tail, chunk))
        self.tail = samples[-OVERLAP:]

        spectrum = self.spectrum_model.run(
            None, {"input": samples[None].astype(np.float32)}
        )[0].reshape(-1, 32) / 10 + 2
        self.spectrum = np.concatenate((self.spectrum, spectrum))[-SPECTRUM_FRAMES:]

        feature = self.feature_model.run(
            None, {"input_1": self.spectrum[None, :, :, None].astype(np.float32)}
        )[0].reshape(1, 96)
        self.features = np.concatenate((self.features, feature))[-FEATURES:]

        return float(self.wake_model.run(
            None, {"x.1": self.features[None].astype(np.float32)}
        )[0].item())

    def heard(self, samples):
        """Feed 16 kHz int16 audio. Returns True when "Hey Jarvis" is heard."""

        self.pending = np.concatenate((self.pending, samples))
        self.score = 0.0
        self.samples_after = 0

        while len(self.pending) >= CHUNK:
            chunk, self.pending = self.pending[:CHUNK], self.pending[CHUNK:]
            score = self._score(chunk)
            if score >= self.threshold > self.score:
                self.samples_after = len(self.pending)
            self.score = max(self.score, score)

        return self.score >= self.threshold
