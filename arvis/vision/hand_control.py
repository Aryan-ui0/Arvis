"""Runs the camera while hand control is on.

Pictures are looked at in memory and thrown away. They are never saved or sent.
"""

import sys
import threading
import time

from arvis.vision import hand_tracker
from arvis.vision.gestures import Gestures

LOOKS_PER_SECOND = 15
RESTING_LOOKS = 5      # to save battery while there is no hand
REST_AFTER = 5         # seconds
START_SECONDS = 30     # the first time, the model has to download

# Set by the window. Called with what to show, or "" when the camera is off.
show_status = None

_lock = threading.Lock()
_thread = None
_stop = threading.Event()


class CameraProblem(Exception):
    """The camera can't be used."""


def is_on():
    return _thread is not None and _thread.is_alive() and not _stop.is_set()


def _show(text):
    if show_status:
        show_status(text)


def _open_camera(number):
    import cv2
    # DirectShow opens much faster than the usual way on Windows.
    ways = (cv2.CAP_DSHOW, cv2.CAP_ANY) if sys.platform == "win32" else (cv2.CAP_ANY,)
    for way in ways:
        camera = cv2.VideoCapture(number, way)
        if camera.isOpened():
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            if camera.read()[0]:
                return camera
        camera.release()
    raise CameraProblem


def _watch(camera, tracker, act, minutes, stop):
    gestures = Gestures()
    last_hand = time.monotonic()
    last_look = 0.0
    missed = 0
    shown = None
    shown_until = 0.0

    while not stop.is_set():
        if not camera.grab():
            missed += 1
            if missed > 30:
                raise CameraProblem
            time.sleep(0.05)
            continue
        missed = 0

        now = time.monotonic()
        resting = now - last_hand > REST_AFTER
        if now - last_look < 1 / (RESTING_LOOKS if resting else LOOKS_PER_SECOND) - 0.01:
            continue
        last_look = now
        ok, picture = camera.retrieve()
        if not ok:
            continue

        points = tracker.find(picture)
        if points is not None:
            last_hand = now
        elif now - last_hand > minutes * 60 > 0:
            print("\n[HANDS] No hand for a while, so the camera is off.")
            return

        text = None
        for name, amount in gestures.update(points, picture.shape[1], now):
            if stop.is_set():
                return
            text = act(name, amount) or text
        if text:
            shown_until = now + 1.2
        elif now < shown_until:
            continue
        else:
            text = "I see your hand" if points is not None else "Hand control is on"
        if text != shown:
            shown = text
            _show(text)


def _run(act, number, minutes, stop, ready, problem):
    camera = None
    try:
        tracker = hand_tracker.HandTracker(hand_tracker.download())
        if stop.is_set():
            return
        camera = _open_camera(number)
        ready.set()
        _watch(camera, tracker, act, minutes, stop)
    except Exception as error:
        problem.append(error)
        print(f"\n[HANDS] {error!r}")
    finally:
        stop.set()
        if camera is not None:
            camera.release()
        _show("")
        ready.set()


def turn_on(act, camera=0, minutes=3):
    """Start watching. act(name, amount) does a gesture and returns what to show.

    Returns False if it is still starting. Raises if it can't start.
    """
    global _thread, _stop
    with _lock:
        if is_on():
            return True
        if _thread is not None:
            _thread.join(timeout=3)
        _stop = threading.Event()
        ready, problem = threading.Event(), []
        _thread = threading.Thread(
            target=_run, args=(act, camera, minutes, _stop, ready, problem),
            name="ARVIS-Hands", daemon=True
        )
        _thread.start()
    done = ready.wait(START_SECONDS)
    if problem:
        raise problem[0]
    return done


def turn_off():
    """Stop watching. Returns whether the camera is really off."""
    _stop.set()
    if _thread is not None and _thread is not threading.current_thread():
        _thread.join(timeout=3)
        return not _thread.is_alive()
    return True
