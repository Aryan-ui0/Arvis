"""Finger mouse: your fingertip moves the pointer, and a pinch clicks.

A pinch also moves the fingertip, so the pointer stops as soon as the fingers
start to close, and the click lands where you were pointing just before that.

The click happens when the fingers open again, like letting go of a mouse
button. Closing your hand or putting it down also brings the fingers together,
but then they don't open back into a pointing finger, so nothing is clicked.
"""

import math
from collections import deque

import numpy as np

from arvis.vision.gestures import Gestures

# The part of the picture that covers the whole screen: left, top, right,
# bottom. Smaller than the picture, so the hand never has to leave it.
REACH = (0.18, 0.12, 0.82, 0.68)
CLOSING, CLOSED, OPEN = 0.55, 0.36, 0.45  # thumb to fingertip, in palms
FIST = 0.4            # in a fist, the fingertip is this close to its knuckle
READY = 0.4           # seconds of pointing before a pinch can click
SLOW = 0.06           # seconds between pictures; then one touch has to be enough
LONGEST = 1.0         # seconds; a longer pinch isn't a click
OPENING = 0.3         # seconds the fingers get to open again
MOVED = 0.35          # palms the hand may move during a click
REWIND = 0.1          # seconds
SAME_SPOT = 0.8       # a second pinch this soon is a double click
GAP = 0.3             # seconds the hand may be lost
SMALLEST = 0.1        # of the picture; a smaller hand is too far away


class Smooth:
    """The "one euro" filter: steady when slow, quick when fast."""

    STEADY, QUICK = 1.0, 5.0

    def __init__(self):
        self.value = None

    def __call__(self, value, passed):
        if self.value is None:
            self.value, self.speed = value, np.zeros(2)
            return value

        def share(cutoff):
            return 1 / (1 + 1 / (2 * math.pi * cutoff * passed))

        self.speed = self.speed + share(1.0) * ((value - self.value) / passed - self.speed)
        cutoff = self.STEADY + self.QUICK * float(np.linalg.norm(self.speed))
        self.value = self.value + share(cutoff) * (value - self.value)
        return self.value


class Pointer:

    def __init__(self):
        self.others = Gestures(scrolls={"two": -1, "three": 1}, allowed=("two", "three", "fist"))
        self.shape = None       # for the window: what it sees
        self.time = None
        self.lost()

    def lost(self):
        self.smooth = Smooth()
        self.trail = deque(maxlen=12)
        self.spot = None
        self.aimed = None       # where a click will land
        self.since = None       # pointing since
        self.pinched = False
        self.touches = 0        # pictures in a row
        self.touched = None     # when the fingers met
        self.place = None       # where the hand was when they started to close
        self.parted = None      # when they let go
        self.frozen = False
        self.clicked = (-10.0, None)

    def update(self, points, size, now, spatial=None):
        """size is the picture's (width, height).

        Returns ("move" or "click", (x, y)) with 0 to 1 across the screen,
        and what Gestures returns for scrolling and stopping.
        """
        passed = 1 / 30 if self.time is None else min(max(now - self.time, 0.005), 0.3)
        if points is None:
            if self.time is not None and now - self.time > GAP:
                self.lost()
                self.shape = None
            return self.others.update(None, size[0], now)
        self.time = now

        if float(np.ptp(points, axis=0).max()) < SMALLEST * size[0]:
            self.lost()
            self.shape = "far"
            return []

        solid = points if spatial is None else spatial

        def far(a, b):
            return float(np.linalg.norm(solid[a] - solid[b]))

        palm = max(far(0, 9), 1e-6)
        gap, reach = far(4, 8) / palm, far(5, 8) / palm
        others = self.others.update(points, size[0], now, spatial)

        middle_out = far(0, 12) > 1.13 * far(0, 10)
        pinching = reach > FIST and gap < (OPEN if self.pinched else CLOSED)
        pointing = far(0, 8) > 1.13 * far(0, 6) and not middle_out
        # Halfway through a pinch the finger is bent, but it is still pointing.
        closing = reach > FIST and gap < CLOSING and self.since is not None

        if not (pinching or pointing or closing):
            self.lost()
            self.shape = self.others.shape
            return others

        left, top, right, bottom = REACH
        x = 1 - points[8][0] / size[0]  # mirrored, like looking in a mirror
        raw = np.clip([(x - left) / (right - left),
                       (points[8][1] / size[1] - top) / (bottom - top)], 0, 1)

        if self.since is None:
            self.since = now
        doing = []

        # The knuckles don't move in a pinch, only when the whole hand does.
        flat = max(float(np.linalg.norm(points[0] - points[9])), 1e-6)
        place = points[[0, 5, 9, 17]].mean(0)

        if gap < CLOSING:
            if not self.frozen:
                self.frozen = True
                self.place = place
                before = [spot for when, spot in self.trail if when <= now - REWIND]
                self.spot = before[-1] if before else self.spot
                if now - self.clicked[0] < SAME_SPOT:
                    self.spot = self.clicked[1]
                self.aimed = self.spot
                if self.spot is not None:
                    doing.append(("move", tuple(self.spot)))
        else:
            if self.frozen:
                self.frozen = False
                self.smooth = Smooth()
            # Right after a click, stay there in case it is a double click.
            if now - self.clicked[0] >= SAME_SPOT or self.clicked[1] is None or \
                    float(np.abs(raw - self.clicked[1]).max()) > 0.06:
                self.clicked = (-10.0, None)
                self.spot = self.smooth(raw, passed)
                self.trail.append((now, self.spot))
                doing.append(("move", tuple(self.spot)))

        if self.touched and float(np.linalg.norm(place - self.place)) > MOVED * flat:
            self.touched = None

        self.touches = self.touches + 1 if pinching else 0
        if self.touches >= (1 if passed > SLOW else 2) and not self.pinched:
            self.pinched = True
            self.parted = None
            ready = self.spot is not None and now - self.since >= READY
            self.touched = now if ready else None
        elif not pinching and self.pinched:
            self.pinched = False
            self.parted = now
            if self.touched and now - self.touched > LONGEST:
                self.touched = None

        if self.touched and self.parted:
            if now - self.parted > OPENING:
                self.touched = None
            elif pointing and gap >= CLOSING:
                self.touched = None
                self.clicked = (now, self.aimed)
                self.spot = self.aimed
                doing = [("click", tuple(self.aimed))]

        self.shape = "pinch" if self.pinched else "pointing"
        return doing
