"""Play a song in the Spotify app.

Spotify's official way needs a Premium account. This uses the app's own quick
search instead (Ctrl+K, type, Shift+Enter), as you would by hand. Keys are only
pressed while Spotify is the window in front, so nothing is typed elsewhere.
"""

import ctypes
import os
import time

try:
    import psutil
except ImportError:
    psutil = None

CTRL, SHIFT, ALT, ENTER, K = 0x11, 0x10, 0x12, 0x0D, 0x4B
KEY_UP, UNICODE = 0x2, 0x4
RESTORE = 9

OPEN_SECONDS = 20       # for the window to appear
START_SECONDS = 6       # for a newly started Spotify to finish loading
RESULT_SECONDS = 2      # for the search results
PLAY_SECONDS = 6        # for the song to start


class _Key(ctypes.Structure):
    _fields_ = [("key", ctypes.c_uint16), ("scan", ctypes.c_uint16),
                ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("extra", ctypes.c_void_p)]


class _Mouse(ctypes.Structure):
    # Not used, but Windows checks the size, and this is the largest kind.
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32),
                ("data", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("extra", ctypes.c_void_p)]


class _Either(ctypes.Union):
    _fields_ = [("key", _Key), ("mouse", _Mouse)]


class _Input(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("either", _Either)]


class NotInFront(Exception):
    """Another window is in front, so no keys may be pressed."""


def _user32():
    return ctypes.windll.user32


def _is_spotify(window):
    process = ctypes.c_uint32()
    _user32().GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(process))
    try:
        return psutil.Process(process.value).name().lower() == "spotify.exe"
    except (psutil.Error, ValueError):
        return False


def _title(window):
    text = ctypes.create_unicode_buffer(300)
    _user32().GetWindowTextW(ctypes.c_void_p(window), text, 300)
    return text.value


def find_window():
    """Return Spotify's main window, or None."""

    found = []
    kind = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p
    )

    def check(window, _):
        if _user32().IsWindowVisible(ctypes.c_void_p(window)) and _title(window) \
                and _is_spotify(window):
            found.append(window)
            return 0
        return 1

    _user32().EnumWindows(kind(check), None)
    return found[0] if found else None


def _bring_to_front(window):
    user32 = _user32()
    if user32.IsIconic(ctypes.c_void_p(window)):
        user32.ShowWindow(ctypes.c_void_p(window), RESTORE)
    # Windows only lets an app change the front window after a key press.
    user32.keybd_event(ALT, 0, 0, 0)
    user32.SetForegroundWindow(ctypes.c_void_p(window))
    user32.keybd_event(ALT, 0, KEY_UP, 0)


def _in_front():
    window = _user32().GetForegroundWindow()
    return bool(window) and _is_spotify(window)


def _send(events):
    """Press and release keys, all in one go so nothing can get in between."""
    if not _in_front():
        raise NotInFront
    inputs = (_Input * len(events))()
    for item, (key, scan, flags) in zip(inputs, events):
        item.kind = 1
        item.either.key = _Key(key, scan, flags, 0, None)
    _user32().SendInput(len(events), inputs, ctypes.sizeof(_Input))


def _shortcut(held, key):
    _send([(held, 0, 0), (key, 0, 0), (key, 0, KEY_UP), (held, 0, KEY_UP)])


def _type(text):
    data = text.encode("utf-16-le")
    codes = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    _send([(0, code, UNICODE | up) for code in codes for up in (0, KEY_UP)])


def _wait(check, seconds):
    end = time.monotonic() + seconds
    while True:
        result = check()
        if result or time.monotonic() > end:
            return result
        time.sleep(0.2)


def play(query):
    """Play the best match. Returns what is now playing, or None if it didn't
    start. Raises OSError if Spotify isn't installed."""

    if psutil is None:
        return None

    # Only what can be typed: no Enter or Tab hidden in the text.
    query = " ".join("".join(c if c.isprintable() else " " for c in query).split())[:100]

    window = find_window()
    if not window:
        os.startfile("spotify:")
        window = _wait(find_window, OPEN_SECONDS)
        if not window:
            return None
        time.sleep(START_SECONDS)
        window = find_window() or window

    before = _title(window)

    try:
        _bring_to_front(window)
        if not _wait(_in_front, 2):
            raise NotInFront
        _shortcut(CTRL, K)
        time.sleep(0.6)
        _type(query)
        time.sleep(RESULT_SECONDS)
        _shortcut(SHIFT, ENTER)
    except NotInFront:
        print("\n[SPOTIFY] Another window was in front, so I stopped.")
        return None

    # The title is "Artist - Song" while playing, and "Spotify ..." when not.
    def started():
        title = _title(window)
        if not title or title.lower().startswith("spotify"):
            return None
        words = [word for word in query.lower().split() if len(word) > 2]
        if title != before or any(word in title.lower() for word in words):
            return title
        return None

    return _wait(started, PLAY_SECONDS)
