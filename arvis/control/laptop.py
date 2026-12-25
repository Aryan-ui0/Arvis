"""The laptop itself: brightness, locking, shutting down, and moving windows
out of the way."""

import ctypes
import subprocess

from arvis.control import windows_input as win

MINIMISE, MAXIMISE = 6, 3
WINDOWS_KEY = 0x5B
SHUTDOWN_SECONDS = 20   # time left to change your mind

_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _powershell(command):
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=15, creationflags=_HIDDEN
    )
    if done.returncode:
        raise OSError(done.stderr.strip()[:200] or "PowerShell couldn't do that.")
    return done.stdout.strip()


def set_brightness(level=None, change=0):
    """Set the built-in screen to a level, or change it. Returns the new level.

    Raises OSError if the screen can't be controlled, such as most monitors.
    """
    if level is None:
        now = _powershell(
            "$ErrorActionPreference = 'Stop'; (Get-CimInstance -Namespace root/WMI "
            "-ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness"
        )
        if not now.isdigit():
            raise OSError("This screen doesn't say how bright it is.")
        level = int(now) + int(change)
    level = max(5, min(100, int(level)))  # never completely dark
    _powershell(
        "$ErrorActionPreference = 'Stop'; Get-CimInstance -Namespace root/WMI "
        "-ClassName WmiMonitorBrightnessMethods | Invoke-CimMethod -MethodName "
        f"WmiSetBrightness -Arguments @{{Timeout = [uint32]1; Brightness = [byte]{level}}}"
    )
    return level


def lock():
    return bool(ctypes.windll.user32.LockWorkStation())


def shut_down(restart=False):
    """Apps are asked to close, so they can still offer to save work."""
    done = subprocess.run(
        ["shutdown", "/r" if restart else "/s", "/t", str(SHUTDOWN_SECONDS)],
        capture_output=True, timeout=10, creationflags=_HIDDEN
    )
    return done.returncode == 0


def cancel_shut_down():
    done = subprocess.run(
        ["shutdown", "/a"], capture_output=True, timeout=10, creationflags=_HIDDEN
    )
    return done.returncode == 0


def sleep():
    return bool(ctypes.windll.powrprof.SetSuspendState(0, 0, 0))


def change_window(how):
    """Minimise or maximise the window in front. False if there is none."""
    window = win.front_window()
    # The desktop counts as a window too, and must stay where it is.
    if not window or win.title(window) in ("", "Program Manager"):
        return False
    ctypes.windll.user32.ShowWindowAsync(
        ctypes.c_void_p(window), {"minimise": MINIMISE, "maximise": MAXIMISE}[how]
    )
    return True


def show_desktop():
    win.press(None, WINDOWS_KEY, ord("D"))
