"""Turns the points of a hand into gestures.

Hands move all the time, so a shape has to be seen a few times before it counts.
All distances are measured in palms, so it works the same near the camera and
further away.
"""

from collections import Counter, deque

import numpy as np

LOOKS, NEEDED = 5, 3  # a shape counts when it is in 3 of the last 5 pictures
HOLD_PALM = 0.6       # more seconds, held still
HOLD_FIST = 0.4
HOLD_THREE = 0.3
NEXT_TAB_EVERY = 1.2   # seconds, while three fingers stay up
HOLD_PALM_AFTER_ACTING = 1.5  # opening your hand is how you stop scrolling
STILL = 0.5           # palms
TOO_FAST = 4          # palms per second
SCROLL_START = 5      # steps per second
SCROLL_FASTEST = 16
SCROLL_SPEEDS_UP = 4  # steps per second, every second
VOLUME_STEP = 0.15    # palms for each 2%
SMALLEST = 0.05       # a palm smaller than this part of the picture is too far away

NAMES = {
    "one": "One finger", "two": "Two fingers", "three": "Three fingers",
    "palm": "Open palm",
    "pinch": "Pinch", "fist": "Fist", "far": "Move your hand closer",
    "tilted": "Hold your hand upright", "pointing": "Pointing",
    "other": "I see your hand",
}
GESTURES = ("one", "two", "three", "palm", "pinch", "fist")


def shape_of(points, width, spatial=None):
    """Name the shape of a hand: one of the names above.

    The 3D points say how bent each finger is, even if it points at the camera.
    """
    palm = float(np.linalg.norm(points[0] - points[9]))
    if palm < SMALLEST * width:
        return "far"
    # Fingers up, the way you'd show a hand to someone. Not resting on a desk.
    if points[0][1] - points[9][1] < 0.5 * palm:
        return "tilted"

    solid = points if spatial is None else spatial

    def far(a, b):
        return float(np.linalg.norm(solid[a] - solid[b]))

    palm = max(far(0, 9), 1e-6)
    reach = [far(0, tip) / max(far(0, tip - 2), 1e-6) for tip in (8, 12, 16, 20)]
    out = [value > 1.13 for value in reach]

    if far(4, 8) < 0.35 * palm and all(out[1:]):
        return "pinch"
    if all(out):
        return "palm" if far(4, 5) > 0.35 * palm else "other"
    if out == [True, True, False, False]:
        return "two"
    if out == [True, True, True, False]:
        return "three"
    if out == [True, False, False, False]:
        return "one"
    if not any(out) and far(4, 5) < 0.8 * palm:
        return "fist"
    return "other"


class Gestures:

    def __init__(self, scrolls=None, allowed=GESTURES):
        self.scrolls = scrolls or {"one": 1, "two": -1}
        self.allowed = allowed
        self.recent = deque(maxlen=LOOKS)
        self.shape = None      # the shape we believe
        self.since = 0.0
        self.place = None
        self.start = None
        self.time = None
        self.done = False
        self.owed = 0.0        # parts of a scroll step
        self.hold = HOLD_PALM
        self.acted = -10.0

    def update(self, points, width, now, spatial=None):
        """Return what to do: ("scroll" or "volume", steps),
        ("next", 0), ("pause", 0), ("stop", 0)."""
        passed = 0.0 if self.time is None else min(now - self.time, 0.3)
        if self.time is not None and now - self.time > 1:
            self.recent.clear()
        self.time = now
        seen = None if points is None else shape_of(points, width, spatial)
        self.recent.append(seen)

        speed = 0.0
        if points is None:
            self.place = None
        else:
            palm = max(float(np.linalg.norm(points[0] - points[9])), 1e-6)
            place = points[[0, 5, 9, 17]].mean(0)
            if self.place is None:
                self.place = place
            move = (place - self.place) * 0.6  # smooths out shaking
            self.place = self.place + move
            speed = float(np.linalg.norm(move)) / palm / max(passed, 0.01)

        shape, times = Counter(self.recent).most_common(1)[0]
        if times >= NEEDED and shape != self.shape:
            if self.shape in ("one", "two", "three", "pinch"):
                self.acted = now
            self.shape = shape
            self.since, self.start = now, self.place
            self.done, self.owed = False, 0.0
            self.hold = HOLD_PALM_AFTER_ACTING if now - self.acted < 1 else HOLD_PALM
            return []
        # Nothing happens while the hand is changing shape.
        if seen != self.shape or seen not in self.allowed:
            return []
        if self.start is None:
            self.start = self.place

        if seen in self.scrolls:
            rate = min(SCROLL_FASTEST, SCROLL_START + SCROLL_SPEEDS_UP * (now - self.since))
            self.owed += rate * passed
            steps, self.owed = int(self.owed), self.owed % 1
            return [("scroll", steps * self.scrolls[seen])] if steps else []

        if seen == "three":
            if now - self.since < HOLD_THREE:
                return []
            self.since = now + NEXT_TAB_EVERY - HOLD_THREE
            return [("next", 0)]

        if seen in ("palm", "fist"):
            if float(np.linalg.norm(self.place - self.start)) > STILL * palm:
                self.start, self.since = self.place, now
            if self.done or now - self.since < (self.hold if seen == "palm" else HOLD_FIST):
                return []
            self.done = True
            return [("pause" if seen == "palm" else "stop", 0)]

        # Pinch: like dragging a slider. Fast moves, such as lowering your arm,
        # don't count.
        if speed > TOO_FAST:
            self.start = self.place
            return []
        steps = int(float(self.start[1] - self.place[1]) / palm / VOLUME_STEP)
        if not steps:
            return []
        self.start = self.start - np.array([0, steps * VOLUME_STEP * palm])
        return [("volume", steps)]
