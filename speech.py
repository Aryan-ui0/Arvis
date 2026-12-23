"""Turns speech into text on this laptop, without sending any sound online.

Uses NVIDIA's Parakeet TDT 0.6B v2 model (licence CC BY 4.0), in the smaller
version prepared by the sherpa-onnx project. It is downloaded once: 480 MB,
or 660 MB after unpacking. While running it needs about 1 GB of memory.
"""

import hashlib
import os
import shutil
import tarfile
import urllib.request

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FOLDER = os.path.join(HERE, "arvis_data", "models", "parakeet-tdt-0.6b-v2")

MODEL_NAME = os.path.basename(MODEL_FOLDER)

NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
SOURCE = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2"
CHECKSUM = "6fc4426b54aa549a0019b8a75b8dea59164e71790a37ac56a045ad57f915f714"
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
SPACE_NEEDED = 1_500_000_000

RATE = 16000
WINDOW = 400
STEP = 160
FFT = 512
MELS = 128


def is_downloaded(folder=MODEL_FOLDER):
    # The folder only gets its final name once everything is in place.
    return all(os.path.isfile(os.path.join(folder, name)) for name in FILES)


def choose_folder(chosen, report=print):
    """Return the model's folder, moving the model there if it is elsewhere."""

    if not chosen.strip():
        return MODEL_FOLDER

    folder = os.path.join(os.path.abspath(os.path.expanduser(chosen.strip())), MODEL_NAME)

    if os.path.normcase(folder) == os.path.normcase(MODEL_FOLDER):
        return MODEL_FOLDER

    # Fails here if the drive doesn't exist, rather than filling another one.
    os.makedirs(os.path.dirname(folder), exist_ok=True)

    if is_downloaded(MODEL_FOLDER):

        if not is_downloaded(folder):
            report(f"[SPEECH] Moving the speech model to {folder}...")
            copy = folder + ".unpacking"
            shutil.rmtree(copy, ignore_errors=True)
            try:
                shutil.copytree(MODEL_FOLDER, copy)
                shutil.rmtree(folder, ignore_errors=True)
                os.replace(copy, folder)
            finally:
                shutil.rmtree(copy, ignore_errors=True)

        # Only now is the old copy no longer needed.
        shutil.rmtree(MODEL_FOLDER, ignore_errors=True)

    return folder


def download(folder=MODEL_FOLDER, report=print):

    parent = os.path.dirname(folder)
    archive = folder + ".download"
    unpacked = folder + ".unpacking"

    os.makedirs(parent, exist_ok=True)
    if shutil.disk_usage(parent).free < SPACE_NEEDED:
        raise OSError("1.5 GB of free disk space is needed")

    try:

        checksum = hashlib.sha256()
        done = shown = 0

        with urllib.request.urlopen(SOURCE, timeout=30) as response, \
                open(archive, "wb") as file:
            total = int(response.headers.get("Content-Length") or 0)
            while block := response.read(1 << 20):
                file.write(block)
                checksum.update(block)
                done += len(block)
                if total and done * 10 // total > shown:
                    shown = done * 10 // total
                    report(f"[SPEECH] Downloading the speech model: {shown * 10}%")

        if checksum.hexdigest() != CHECKSUM:
            raise ValueError("the speech model did not download correctly")

        report("[SPEECH] Unpacking, this can take a few minutes...")
        shutil.rmtree(unpacked, ignore_errors=True)
        os.makedirs(unpacked)

        with tarfile.open(archive, "r:bz2") as tar:
            for member in tar:
                name = member.name.rpartition("/")[2]
                if member.isfile() and name in FILES:
                    with open(os.path.join(unpacked, name), "wb") as file:
                        shutil.copyfileobj(tar.extractfile(member), file, 1 << 20)

        if not is_downloaded(unpacked):
            raise ValueError("the speech model is incomplete")

        shutil.rmtree(folder, ignore_errors=True)
        os.replace(unpacked, folder)

    finally:

        shutil.rmtree(unpacked, ignore_errors=True)
        if os.path.exists(archive):
            os.remove(archive)


def _mel_filters():
    """Triangular filters spaced the way people hear pitch (Slaney's scale)."""

    def to_mel(hz):
        return np.where(hz < 1000, hz * 3 / 200,
                        15 + 27 * np.log(np.maximum(hz, 1e-9) / 1000) / np.log(6.4))

    def to_hz(mel):
        return np.where(mel < 15, mel * 200 / 3, 1000 * np.exp((mel - 15) * np.log(6.4) / 27))

    edges = to_hz(np.linspace(to_mel(np.array(0.0)), to_mel(np.array(RATE / 2)), MELS + 2))
    bins = np.linspace(0, RATE / 2, FFT // 2 + 1)
    rising = (bins - edges[:-2, None]) / (edges[1:-1] - edges[:-2])[:, None]
    falling = (edges[2:, None] - bins) / (edges[2:] - edges[1:-1])[:, None]
    filters = np.maximum(0, np.minimum(rising, falling))
    return filters * (2 / (edges[2:] - edges[:-2]))[:, None]


class SpeechRecognizer:

    def __init__(self, folder=MODEL_FOLDER):

        import onnxruntime

        options = onnxruntime.SessionOptions()
        # Leave some of the processor free for everything else.
        options.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
        options.inter_op_num_threads = 1

        self.encoder, self.decoder, self.joiner = (
            onnxruntime.InferenceSession(
                os.path.join(folder, name), options, providers=["CPUExecutionProvider"]
            )
            for name in FILES[:3]
        )

        with open(os.path.join(folder, "tokens.txt"), encoding="utf-8") as file:
            self.tokens = [line.rsplit(" ", 1)[0] for line in file if line.strip()]

        self.blank = len(self.tokens) - 1
        self.filters = _mel_filters()
        padding = (FFT - WINDOW) // 2
        self.window = np.pad(np.hanning(WINDOW), padding)

    def _features(self, samples):

        audio = samples.astype(np.float64) / 32768
        audio = np.append(audio[:1], audio[1:] - 0.97 * audio[:-1])
        audio = np.pad(audio, FFT // 2)

        frames = np.lib.stride_tricks.sliding_window_view(audio, FFT)[::STEP]
        power = np.abs(np.fft.rfft(frames * self.window, axis=1)) ** 2
        mel = np.log(power @ self.filters.T + 2 ** -24)

        mel = (mel - mel.mean(axis=0)) / (mel.std(axis=0, ddof=1) + 1e-5)
        return mel.T[None].astype(np.float32)

    def _predict(self, token, state):
        output, _, first, second = self.decoder.run(None, {
            "targets": np.array([[token]], dtype=np.int32),
            "target_length": np.array([1], dtype=np.int32),
            "states.1": state[0],
            "onnx::Slice_3": state[1]
        })
        return output, (first, second)

    def transcribe(self, samples):
        """samples: 16 kHz int16 audio."""

        if len(samples) < RATE // 10:
            return ""

        features = self._features(samples)
        encoded, lengths = self.encoder.run(None, {
            "audio_signal": features,
            "length": np.array([features.shape[2]], dtype=np.int64)
        })

        empty = np.zeros((2, 1, 640), dtype=np.float32)
        prediction, state = self._predict(self.blank, (empty, empty))
        found = []
        position = here = 0

        while position < lengths[0]:

            scores = self.joiner.run(None, {
                "encoder_outputs": encoded[:, :, position:position + 1],
                "decoder_outputs": prediction
            })[0].reshape(-1)

            token = int(scores[:self.blank + 1].argmax())
            # The model also says how far to move on before the next token.
            skip = int(scores[self.blank + 1:].argmax())

            if token != self.blank:
                found.append(token)
                prediction, state = self._predict(token, state)
                here += 1

            if skip == 0 and (token == self.blank or here >= 10):
                skip = 1
            if skip:
                position += skip
                here = 0

        return "".join(self.tokens[t] for t in found).replace("\u2581", " ").strip()
