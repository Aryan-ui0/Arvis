"""Finds a hand in a picture, on this laptop.

Uses the two small models inside Google's MediaPipe hand landmarker (licence
Apache 2.0, 8 MB, downloaded once). They run in OpenCV instead of the MediaPipe
package, because that package reports usage to Google.
"""

import hashlib
import math
import os
import urllib.request
import zipfile

import numpy as np

from arvis.paths import ROOT

MODEL_FILE = os.path.join(ROOT, "arvis_data", "models", "hand_landmarker.task")
SOURCE = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
          "hand_landmarker/float16/1/hand_landmarker.task")
CHECKSUM = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"

PALM_SIZE, HAND_SIZE = 192, 224
SURE = 0.5

# The 21 points: 0 is the wrist, then 4 for each finger from the thumb.
STEADY = [0, 1, 2, 3, 5, 6, 9, 10, 13, 14, 17, 18]  # all but the fingertips


def download(path=MODEL_FILE):
    if os.path.isfile(path):
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with urllib.request.urlopen(SOURCE, timeout=20) as response:
        data = response.read(20_000_000)
    if hashlib.sha256(data).hexdigest() != CHECKSUM:
        raise ValueError("the hand model did not download correctly")
    with open(path + ".tmp", "wb") as file:
        file.write(data)
    os.replace(path + ".tmp", path)
    return path


def _centres():
    """The spots on the picture that each guess of the palm model is about."""
    spots = []
    for cells, guesses in ((24, 2), (12, 6)):
        row = (np.arange(cells) + 0.5) / cells
        y, x = np.meshgrid(row, row, indexing="ij")
        spots.append(np.repeat(np.stack([x.ravel(), y.ravel()], 1), guesses, 0))
    return np.concatenate(spots)


def _turn(points, angle):
    cos, sin = math.cos(angle), math.sin(angle)
    return points @ np.array([[cos, sin], [-sin, cos]])


def _angle(wrist, fingers):
    """How far the hand is turned from pointing straight up."""
    x, y = fingers - wrist
    return math.atan2(x, -y)


class HandTracker:

    def __init__(self, path=MODEL_FILE):
        import cv2  # slow to load, so only once hand control is used
        self.cv = cv2
        cv2.setNumThreads(1)  # fast enough, with half the work for the laptop
        with zipfile.ZipFile(path) as models:
            self.palm, self.hand = (
                cv2.dnn.readNetFromTFLite(np.frombuffer(models.read(name), np.uint8))
                for name in ("hand_detector.tflite", "hand_landmarks_detector.tflite")
            )
        self.centres = _centres()
        self.square = None  # where the hand was: centre, size, angle
        self.spatial = None  # the same points in 3D, seen from the hand itself

    def find(self, picture):
        """Return the 21 points of a hand, in pixels, or None."""
        if self.square is None:
            self.square = self._find_palm(picture)
        if self.square is None:
            return None
        points = self._find_points(picture, *self.square)
        self.square = None if points is None else self._around(points)
        return points

    def _run(self, net, picture):
        net.setInput(self.cv.dnn.blobFromImage(picture, 1 / 255, swapRB=True))
        return net.forward(net.getUnconnectedOutLayersNames())

    def _find_palm(self, picture):
        height, width = picture.shape[:2]
        side = max(height, width)
        scale = PALM_SIZE / side
        left, top = (side - width) / 2, (side - height) / 2
        small = self.cv.warpAffine(
            picture, np.float32([[scale, 0, left * scale], [0, scale, top * scale]]),
            (PALM_SIZE, PALM_SIZE), flags=self.cv.INTER_AREA
        )
        guesses, scores = self._run(self.palm, small)
        best = int(scores[0, :, 0].argmax())
        if scores[0, best, 0] < math.log(SURE / (1 - SURE)):
            return None
        guess = guesses[0, best].reshape(-1, 2) / PALM_SIZE
        size = float(guess[1].max()) * side
        spots = (guess + self.centres[best]) * side - (left, top)
        angle = _angle(spots[2], spots[4])  # wrist to the middle finger's base
        # The palm is known; make room for the fingers above it.
        centre = spots[0] + _turn(np.array([0, -0.5 * size]), angle)
        return centre, size * 2.6, angle

    def _find_points(self, picture, centre, size, angle):
        if not 10 < size < 10 * max(picture.shape):
            return None
        corners = np.array([[-0.5, -0.5], [0.5, -0.5], [-0.5, 0.5]]) * size
        matrix = self.cv.getAffineTransform(
            np.float32(centre + _turn(corners, angle)),
            np.float32([[0, 0], [HAND_SIZE, 0], [0, HAND_SIZE]])
        )
        crop = self.cv.warpAffine(picture, matrix, (HAND_SIZE, HAND_SIZE))
        points, sure, _, spatial = self._run(self.hand, crop)
        if float(sure[0, 0]) < SURE:
            return None
        self.spatial = spatial.reshape(21, 3)
        points = points.reshape(21, 3)[:, :2] / HAND_SIZE - 0.5
        return centre + _turn(points * size, angle)

    def _around(self, points):
        """Where to look in the next picture."""
        angle = _angle(points[0], (points[6] + points[14] + 2 * points[10]) / 4)
        straight = _turn(points[STEADY], -angle)
        low, high = straight.min(0), straight.max(0)
        size = float((high - low).max())
        middle = (low + high) / 2 - (0, 0.1 * (high - low)[1])
        return _turn(middle, angle), size * 2, angle
