"""The voice built into Windows, for when the internet voice can't be reached.

It sounds more like a robot, but it needs no internet.
"""

import os
import sys
import tempfile
import wave

import numpy as np

# Microsoft's numbers: 16 kHz with 16 bits and one channel, and a new file.
SOUND_16K_MONO, NEW_FILE = 18, 3


def speak(text, speed=0):
    """Return the text as 16 kHz int16 sound. Raises if Windows has no voice."""

    if sys.platform != "win32":
        raise OSError("Only Windows has this voice.")

    sys.coinit_flags = 0  # the same as browser.py; read when first imported
    import comtypes
    import comtypes.client

    handle, path = tempfile.mkstemp(suffix=".wav")
    os.close(handle)
    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    try:
        voice = comtypes.client.CreateObject("SAPI.SpVoice")
        stream = comtypes.client.CreateObject("SAPI.SpFileStream")
        stream.Format.Type = SOUND_16K_MONO
        stream.Open(path, NEW_FILE)
        voice.AudioOutputStream = stream
        voice.Rate = max(-10, min(10, round(speed / 10)))
        voice.Speak(text)
        stream.Close()
        del voice, stream
        with wave.open(path) as sound:
            if (sound.getframerate(), sound.getsampwidth(), sound.getnchannels()) != (16000, 2, 1):
                raise ValueError("Windows gave another kind of sound.")
            return np.frombuffer(sound.readframes(sound.getnframes()), dtype=np.int16)
    finally:
        comtypes.CoUninitialize()
        os.remove(path)
