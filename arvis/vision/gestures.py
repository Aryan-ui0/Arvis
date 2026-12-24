"""Turns the points of a hand into gestures.

Hands move all the time, so a shape has to be held before it counts, and fast
movements, such as lowering your arm, are ignored. All distances are measured
in palms, so it works the same near the camera and further away.
"""

import numpy as np

SETTLE = 0.2          # seconds before a new shape is believed
HOLD_PALM = 0.6       # more seconds, held still
HOLD_FIST = 0.4
HOLD_PALM_AFTER_MOVING = 1.5  # opening your hand is how you stop scrolling
STILL = 0.5           # palms
TOO_FAST = 4          # palms per second
SCROLL_START = 0.4    # palms from where you began
SCROLL_FASTEST = 12   # steps per second
VOLUME_STEP = 0.15    # palms for each 2%
SMALLEST = 0.06       # a palm smaller than this part of the picture is too far away


def shape_of(points, width):
    """Name the shape of a hand: palm, fist, two, pinch or None."""
    wrist = points[0]

    def far(a, b):
        return float(np.linalg.norm(points[a] - points[b]))

    palm = far(0, 9)
    # Fingers up, the way you'd show a hand to someone. Not resting on a desk.
    if palm < SMALLEST * width or wrist[1] - points[9][1] < 0.7 * palm:
        return None

    reach = [far(0, tip) / max(far(0, tip - 2), 1e-6) for tip in (8, 12, 16, 20)]
    out = [value > 1.15 for value in reach]
    curled = [value < 1.0 for value in reach]

    if far(4, 8) < 0.35 * palm and all(out[1:]):
        return "pinch"
    if all(out) and far(4, 5) > 0.4 * palm:
        return "palm"
    if out[0] and out[1] and not out[2] and not out[3]:
        return "two"
    if all(curled) and far(4, 5) < 0.7 * palm:
        return "fist"
    return None


class Gestures:

    def __init__(self):
        self.shape = None      # the shape we believe
        self.seen = None       # the shape in the latest picture
        self.seen_since = 0.0
        self.since = 0.0
        self.place = None
        self.start = None
        self.time = None
        self.done = False
        self.owed = 0.0        # parts of a scroll step
        self.hold = HOLD_PALM
        self.moved_until = -10.0

    def update(self, points, width, now):
        """Return what to do: ("scroll" or "volume", steps), ("pause", 0), ("stop", 0)."""
        passed = 0.0 if self.time is None else min(now - self.time, 0.3)
        self.time = now
        shape = None if points is None else shape_of(points, width)

        speed = 0.0
        if points is not None:
            palm = max(float(np.linalg.norm(points[0] - points[9])), 1e-6)
            place = points[[0, 5, 9, 17]].mean(0)
            if self.place is None:
                self.place = place
            move = (place - self.place) * 0.6  # smooths out shaking
            self.place = self.place + move
            speed = float(np.linalg.norm(move)) / palm / max(passed, 0.01)
        else:
            self.place = None

        if shape != self.seen:
            self.seen, self.seen_since = shape, now
        if self.seen != self.shape:
            if now - self.seen_since < SETTLE:
                return []
            if self.shape in ("two", "pinch"):
                self.moved_until = now
            self.shape = self.seen
            self.since, self.start = now, self.place
            self.done, self.owed = False, 0.0
            self.hold = HOLD_PALM_AFTER_MOVING if now - self.moved_until < 1 else HOLD_PALM
            return []
        if self.shape is None:
            return []

        up = float(self.start[1] - self.place[1]) / palm  # positive is up

        if self.shape in ("palm", "fist"):
            if float(np.linalg.norm(self.place - self.start)) > STILL * palm:
                self.start, self.since = self.place, now
            hold = self.hold if self.shape == "palm" else HOLD_FIST
            if self.done or now - self.since < hold:
                return []
            self.done = True
            return [("pause" if self.shape == "palm" else "stop", 0)]

        if self.shape == "two":
            # Like a joystick: hold your hand higher or lower to keep scrolling.
            if abs(up) < SCROLL_START or speed > TOO_FAST:
                return []
            rate = min(SCROLL_FASTEST, 2 + (abs(up) - SCROLL_START) * 8)
            self.owed += rate * passed
            steps, self.owed = int(self.owed), self.owed % 1
            return [("scroll", steps if up > 0 else -steps)] if steps else []

        # Pinch: like dragging a slider.
        if speed > TOO_FAST:
            self.start = self.place
            return []
        steps = int(up / VOLUME_STEP)
        if not steps:
            return []
        self.start = self.start - np.array([0, steps * VOLUME_STEP * palm])
        return [("volume", steps)]
