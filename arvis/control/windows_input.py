"""Finding windows and pressing keys on Windows.

Keys and clicks are only sent while the expected app is in front, so nothing is
ever typed into the wrong window.
"""

import ctypes
import os
import time

CTRL, SHIFT, ALT, ENTER, TAB, ESCAPE = 0x11, 0x10, 0x12, 0x0D, 0x09, 0x1B
LEFT, RIGHT, HOME, END = 0x25, 0x27, 0x24, 0x23
# These share codes with the number pad and must be marked as the real ones.
_EXTENDED = {LEFT, RIGHT, HOME, END}

KEY_EXTENDED, KEY_UP, UNICODE = 0x1, 0x2, 0x4
MOUSE_DOWN, MOUSE_UP, MOUSE_WHEEL = 0x2, 0x4, 0x800
WHEEL_STEP = 120
MINIMISE, RESTORE = 6, 9


class _Key(ctypes.Structure):
    _fields_ = [("key", ctypes.c_uint16), ("scan", ctypes.c_uint16),
                ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("extra", ctypes.c_void_p)]


class _Mouse(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32),
                ("data", ctypes.c_int32), ("flags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("extra", ctypes.c_void_p)]


class _Either(ctypes.Union):
    _fields_ = [("key", _Key), ("mouse", _Mouse)]


class Input(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("either", _Either)]


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int32), ("top", ctypes.c_int32),
                ("right", ctypes.c_int32), ("bottom", ctypes.c_int32)]


class NotInFront(Exception):
    """Another app is in front, so nothing may be pressed."""


def _user32():
    return ctypes.windll.user32


def program_path(window):
    """Where the program a window belongs to is, or ""."""

    process = ctypes.c_uint32()
    _user32().GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(process))

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000, 0, process.value)
    if not handle:
        return ""
    path = ctypes.create_unicode_buffer(1024)
    size = ctypes.c_uint32(1024)
    found = kernel32.QueryFullProcessImageNameW(
        ctypes.c_void_p(handle), 0, path, ctypes.byref(size)
    )
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return path.value if found else ""


def program(window):
    """The file name of the program a window belongs to, e.g. "chrome.exe"."""
    return program_path(window).replace("\\", "/").rsplit("/", 1)[-1].lower()


def title(window):
    text = ctypes.create_unicode_buffer(300)
    _user32().GetWindowTextW(ctypes.c_void_p(window), text, 300)
    return text.value


def area(window):
    rect = Rect()
    _user32().GetWindowRect(ctypes.c_void_p(window), ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def is_minimised(window):
    return bool(_user32().IsIconic(ctypes.c_void_p(window)))


def list_windows():
    """Every window with a title, from front to back."""

    found = []
    callback = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p
    )

    def check(window, _):
        if _user32().IsWindowVisible(ctypes.c_void_p(window)) and title(window):
            found.append(window)
        return 1

    _user32().EnumWindows(callback(check), None)
    return found


def find_window(programs):
    """Return the most recently used window of these programs, or None."""

    found = [window for window in list_windows() if program(window) in programs]
    found.sort(key=is_minimised)  # open windows first, otherwise in order
    return found[0] if found else None


def kind(window):
    """What Windows calls this sort of window."""
    text = ctypes.create_unicode_buffer(100)
    _user32().GetClassNameW(ctypes.c_void_p(window), text, 100)
    return text.value


def is_cloaked(window):
    """Whether Windows hides it, although it says it is visible."""
    hidden = ctypes.c_int(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(window), 14, ctypes.byref(hidden), 4)
    except (OSError, AttributeError):
        return False
    return bool(hidden.value)


def is_open(window):
    return bool(_user32().IsWindowVisible(ctypes.c_void_p(window)))


def process_of(window):
    process = ctypes.c_uint32()
    _user32().GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(process))
    return process.value


def ask_to_close(window):
    """The same as clicking its cross, so the app can still offer to save."""
    _user32().PostMessageW(ctypes.c_void_p(window), 0x10, None, None)


def description(path):
    """What a program calls itself, e.g. "Brave Browser" for brave.exe."""
    version = ctypes.windll.version
    size = version.GetFileVersionInfoSizeW(path, None)
    if not size:
        return ""
    data = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(path, 0, size, data):
        return ""

    def read(what):
        place, length = ctypes.c_void_p(), ctypes.c_uint32()
        if not version.VerQueryValueW(data, what, ctypes.byref(place), ctypes.byref(length)) \
                or not length.value:
            return None
        return place.value, length.value

    language = read("\\VarFileInfo\\Translation")
    if not language:
        return ""
    first, second = (ctypes.c_uint16 * 2).from_address(language[0])
    text = read(f"\\StringFileInfo\\{first:04x}{second:04x}\\FileDescription")
    return ctypes.wstring_at(text[0]) if text else ""


def wait(check, seconds):
    end = time.monotonic() + seconds
    while True:
        result = check()
        if result or time.monotonic() > end:
            return result
        time.sleep(0.2)


def in_front(programs):
    window = _user32().GetForegroundWindow()
    return bool(window) and program(window) in programs


def bring_to_front(window, programs):
    user32 = _user32()
    if is_minimised(window):
        user32.ShowWindow(ctypes.c_void_p(window), RESTORE)
    if user32.GetForegroundWindow() != window:
        # Windows only lets an app change the front window after a key press.
        user32.keybd_event(ALT, 0, 0, 0)
        user32.SetForegroundWindow(ctypes.c_void_p(window))
        user32.keybd_event(ALT, 0, KEY_UP, 0)
    if wait(lambda: in_front(programs), 1):
        return
    # Windows sometimes refuses, but always allows a window that is being restored.
    user32.ShowWindow(ctypes.c_void_p(window), MINIMISE)
    user32.ShowWindow(ctypes.c_void_p(window), RESTORE)
    user32.SetForegroundWindow(ctypes.c_void_p(window))
    if not wait(lambda: in_front(programs), 2):
        raise NotInFront


def _send(events, programs):
    """Send everything in one go, so nothing can get in between."""
    if programs is not None and not in_front(programs):
        raise NotInFront
    inputs = (Input * len(events))()
    for item, event in zip(inputs, events):
        if isinstance(event, _Mouse):
            item.kind = 0
            item.either.mouse = event
        else:
            item.kind = 1
            item.either.key = event
    _user32().SendInput(len(events), inputs, ctypes.sizeof(Input))


def press(programs, *keys):
    """Press keys together, e.g. press(BROWSERS, CTRL, ord("T"))."""
    def event(key, up):
        return _Key(key, 0, up | (KEY_EXTENDED if key in _EXTENDED else 0), 0, None)
    _send([event(key, 0) for key in keys]
          + [event(key, KEY_UP) for key in reversed(keys)], programs)


def clean_text(text, limit=500):
    """Only what can be typed: no Enter or Tab hidden in the text."""
    text = "".join(c if c.isprintable() else " " for c in str(text))
    return " ".join(text.split())[:limit]


def type_text(programs, text):
    data = text.encode("utf-16-le")
    codes = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    _send([_Key(0, code, UNICODE | up, 0, None) for code in codes for up in (0, KEY_UP)],
          programs)


def _with_pointer(x, y, events, programs):
    """Use the mouse somewhere, then put the pointer back."""
    before = Point()
    _user32().GetCursorPos(ctypes.byref(before))
    _user32().SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    try:
        _send(events, programs)
        time.sleep(0.1)
    finally:
        _user32().SetCursorPos(before.x, before.y)


def click(programs, x, y):
    _with_pointer(x, y, [_Mouse(0, 0, 0, MOUSE_DOWN, 0, None),
                         _Mouse(0, 0, 0, MOUSE_UP, 0, None)], programs)


def scroll(programs, x, y, steps):
    """Turn the mouse wheel. Up is positive."""
    _with_pointer(x, y, [_Mouse(0, 0, WHEEL_STEP if steps > 0 else -WHEEL_STEP,
                                MOUSE_WHEEL, 0, None)] * abs(steps), programs)


def point(x, y):
    """Move the pointer. 0 to 1 across the main screen."""
    width, height = _user32().GetSystemMetrics(0), _user32().GetSystemMetrics(1)
    _user32().SetCursorPos(round(x * (width - 1)), round(y * (height - 1)))


def click_here():
    """Press the left button where the pointer is, in any app.

    Only for the finger mouse, where the user is the one pointing.
    """
    _send([_Mouse(0, 0, 0, MOUSE_DOWN, 0, None), _Mouse(0, 0, 0, MOUSE_UP, 0, None)], None)


def front_window():
    return _user32().GetForegroundWindow()


def roll(window, steps):
    """Turn the wheel over the window in front, whatever app it is.

    A wheel can't press or type anything.

    The pointer is only moved if it isn't over the window, and it stays there,
    so it doesn't jump about while scrolling.
    """
    left, top, right, bottom = area(window)
    pointer = Point()
    _user32().GetCursorPos(ctypes.byref(pointer))
    if not (left < pointer.x < right and top < pointer.y < bottom):
        _user32().SetCursorPos(int(left + right) // 2, int(top + bottom) // 2)
        time.sleep(0.05)
    _send([_Mouse(0, 0, WHEEL_STEP if steps > 0 else -WHEEL_STEP,
                  MOUSE_WHEEL, 0, None)] * abs(steps), None)


def roll_here(steps):
    """Turn the wheel wherever the pointer is."""
    _send([_Mouse(0, 0, WHEEL_STEP if steps > 0 else -WHEEL_STEP,
                  MOUSE_WHEEL, 0, None)] * abs(steps), None)


def own_window_in_front():
    """Whether the window in front is ARVIS's."""
    process = ctypes.c_ulong()
    window = _user32().GetForegroundWindow()
    _user32().GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(process))
    return process.value == os.getpid()


def start(address):
    os.startfile(address)
