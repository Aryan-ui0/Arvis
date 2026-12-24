"""Extra wake phrases, such as "wakey wakey".

While ARVIS waits, short bursts of speech are turned into text on this laptop
and compared with the phrases in the settings. Nothing is sent online.
"""

import re
from collections import deque
from difflib import SequenceMatcher

import webrtcvad

RATE = 16000
LEAD_FRAMES = 25        # sound kept from before the speech started
END_SILENCE = 50        # half a second of quiet ends a phrase
MIN_SPEECH = 25
MAX_FRAMES = 400        # longer than this is a conversation, not a phrase
CLOSE_ENOUGH = 0.8

# How the speech model tends to write the phrases it mishears.
HEARD_AS = {
    "wakey wakey": ("wake it wake it", "waky waky", "wiki wiki", "wakie wakie"),
    "daddy's home": ("daddy is home", "dad is home", "that is home"),
}


def _squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def match_phrase(text, phrases):
    """Return the phrase that was said, or None.

    The phrase has to be everything that was said, so that "I need you to
    call me" in a normal conversation doesn't count.
    """

    heard = _squash(re.sub(
        r"^\W*(?:hey\W+)?(?:jarvis|arvis)\b|\b(?:jarvis|arvis)\W*$", "", text.strip(),
        flags=re.IGNORECASE
    ))

    if not heard:
        return None

    best, best_score = None, CLOSE_ENOUGH

    for phrase in phrases:
        for spelling in (phrase, *HEARD_AS.get(phrase.lower().replace("\u2019", "'"), ())):
            target = _squash(spelling)
            score = SequenceMatcher(None, heard, target).ratio() if target else 0
            if score > best_score:
                best, best_score = phrase, score

    return best


class PhraseListener:
    """Picks short bursts of speech out of a continuous stream of sound."""

    def __init__(self):
        self.vad = webrtcvad.Vad(3)
        self.reset()

    def reset(self):
        self.lead = deque(maxlen=LEAD_FRAMES)
        self.frames = []
        self.speech = 0
        self.silence = 0

    def feed(self, frame):
        """Add 10 ms of sound. Returns a finished burst as bytes, or None."""

        speaking = getattr(frame, "speech", None)
        if speaking is None:
            speaking = self.vad.is_speech(frame, RATE)

        if not self.frames:
            self.lead.append(frame)
            if not speaking:
                return None
            self.frames = list(self.lead)
            self.lead.clear()
        elif len(self.frames) <= MAX_FRAMES:
            self.frames.append(frame)
        # Once it is too long, only wait for it to end.

        self.speech += speaking
        self.silence = 0 if speaking else self.silence + 1

        if self.silence < END_SILENCE:
            return None

        burst = b"".join(self.frames)
        wanted = self.speech >= MIN_SPEECH and len(self.frames) <= MAX_FRAMES
        self.reset()
        return burst if wanted else None
