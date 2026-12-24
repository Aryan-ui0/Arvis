"""Runs the camera while hand control is on.

Pictures are looked at in memory and thrown away. They are never saved or sent.
"""

import sys
import threading
import time

from arvis.vision import hand_tracker
from arvis.vision.gestures import NAMES, Gestures
from arvis.vision.pointer import Pointer

LOOKS_PER_SECOND = 15
POINTER_LOOKS = 30     # so the pointer moves smoothly
RESTING_LOOKS = 5      # to save battery while there is no hand
REST_AFTER = 5         # seconds
START_SECONDS = 30     # the first time, the model has to download
VIEW_WIDTH = 400       # pixels, for the window

BONES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9),
         (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16),
         (13, 17), (0, 17), (17, 18), (18, 19), (19, 20)]

# Set by the window. Called with what to show, or "" when the camera is off.
show_status = None

# The latest picture for the window, mirrored, with the hand drawn on it.
picture = None

# True for the finger mouse, instead of the usual gestures.
mouse = False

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


def _draw(frame, points):
    """Make the picture that the window shows."""
    import cv2
    scale = VIEW_WIDTH / frame.shape[1]
    view = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if points is not None:
        spots = [tuple(int(value) for value in point) for point in points * scale]
        for a, b in BONES:
            cv2.line(view, spots[a], spots[b], (255, 231, 84), 2, cv2.LINE_AA)
        for spot in spots:
            cv2.circle(view, spot, 3, (255, 255, 255), -1, cv2.LINE_AA)
    return cv2.cvtColor(cv2.flip(view, 1), cv2.COLOR_BGR2RGB)


def _watch(camera, tracker, act, minutes, stop):
    global picture, mouse
    gestures = pointer = None
    last_hand = time.monotonic()
    last_look = last_view = 0.0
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
        if mouse != (pointer is not None) or gestures is None:
            pointer = Pointer() if mouse else None
            gestures = pointer or Gestures()
        if now - last_view < 1 / (POINTER_LOOKS if mouse else LOOKS_PER_SECOND) - 0.01:
            continue
        ok, frame = camera.retrieve()
        if not ok:
            continue
        last_view = now
        if now - last_hand > REST_AFTER and now - last_look < 1 / RESTING_LOOKS - 0.01:
            picture = _draw(frame, None)
            continue
        last_look = now

        points = tracker.find(frame)
        picture = _draw(frame, points)
        if points is not None:
            last_hand = now
        elif now - last_hand > minutes * 60 > 0:
            print("\n[HANDS] No hand for a while, so the camera is off.")
            mouse = False
            return

        text = None
        size = (frame.shape[1], frame.shape[0]) if pointer else frame.shape[1]
        for name, amount in gestures.update(points, size, now, tracker.spatial):
            if stop.is_set():
                return
            text = act(name, amount) or text
            if name == "click":
                shown = None  # so that every click is shown
        if text:
            shown_until = now + 1.2
        elif now < shown_until:
            continue
        else:
            text = NAMES.get(gestures.shape, "Show me your hand")
        if text != shown:
            shown = text
            _show(text)


def _run(act, number, minutes, stop, ready, problem):
    global picture
    camera = None
    try:
        _show("Starting...")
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
        picture = None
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


def is_pointing():
    return mouse and is_on()


def ask_to_stop():
    """Stop watching, without waiting for it."""
    global mouse
    mouse = False
    _stop.set()


def turn_off():
    """Stop watching. Returns whether the camera is really off."""
    _stop.set()
    if _thread is not None and _thread is not threading.current_thread():
        _thread.join(timeout=3)
        return not _thread.is_alive()
    return True
