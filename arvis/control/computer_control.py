"""Everything ARVIS is allowed to do to the laptop.

Only the actions listed here can run. The language model picks an action by
name, and execute_action() checks its arguments before anything happens.
"""

import base64
import ctypes
import difflib
import io
import os
import re
import shutil
import subprocess
import time
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote, quote_plus, urlsplit

try:
    import psutil
except ImportError:
    psutil = None

from arvis.control import apps
from arvis.control import browser
from arvis.control import dictation
from arvis.control import laptop
from arvis.control import open_windows
from arvis.storage import memory as memory_tools
from arvis.storage import reminders as reminder_tools
from arvis.control import spotify
from arvis.control import web_info
from arvis.vision import hand_control as hands
from arvis.storage.arvis_settings import load_settings

SETTINGS = load_settings()
REMINDERS = reminder_tools.Reminders()
MEMORY = memory_tools.Memory()


@dataclass
class ActionResult:
    ok: bool
    message: str
    needs_confirmation: bool = False
    # Set when confirmation is needed: the (name, arguments) to run after a yes.
    action: tuple | None = None
    # Content for the language model only. It is never read aloud, and the
    # model may not run more actions after seeing it, because someone else
    # may have written it.
    private_text: str = ""
    # A picture of the screen, as a data URL, for the vision model only.
    image: str = ""


# ==================================================
# WHAT ARVIS KNOWS ABOUT
# ==================================================

# Names are launched through Windows itself, which finds installed programs.
APPLICATIONS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "edge": "msedge.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "spotify": "spotify:",
    "chrome": None,   # located by find_chrome()
    "vs code": None,  # located by find_vscode()
}

APP_ALIASES = {
    "google chrome": "chrome",
    "visual studio code": "vs code",
    "vscode": "vs code",
    "explorer": "file explorer",
    "microsoft edge": "edge",
    "microsoft word": "word",
    "microsoft excel": "excel",
    "microsoft powerpoint": "powerpoint",
    "terminal": "command prompt",
    "cmd": "command prompt",
    "calc": "calculator",
    "ms paint": "paint",
}

# The program behind each name, for finding its windows. Any other app is found
# by its own name.
PROGRAMS = {
    "chrome": "chrome.exe",
    "vs code": "Code.exe",
    "notepad": "notepad.exe",
    "calculator": "CalculatorApp.exe",
    "paint": "mspaint.exe",
    "edge": "msedge.exe",
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "spotify": "Spotify.exe",
    "file explorer": "explorer.exe",
}

WEBSITES = {
    "browser": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "you tube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "leetcode": "https://leetcode.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in",
    "wikipedia": "https://www.wikipedia.org",
    "stack overflow": "https://stackoverflow.com",
}

# shell: names also work when OneDrive has moved the folder.
FOLDERS = {
    "downloads": "shell:Downloads",
    "desktop": "shell:Desktop",
    "documents": "shell:Personal",
    "pictures": "shell:My Pictures",
    "music": "shell:My Music",
    "videos": "shell:My Video",
    "screenshots": None,  # located by screenshots_folder()
}

VOLUME_KEYS = {"up": 0xAF, "down": 0xAE, "mute": 0xAD, "unmute": 0xAD}
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1}


# ==================================================
# APPLICATION PATHS
# ==================================================

def _first_file(paths):
    for path in paths:
        path = os.path.expandvars(path)
        if os.path.isfile(path):
            return path
    return None


def find_chrome():
    return shutil.which("chrome") or _first_file([
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ])


def find_vscode():
    on_path = shutil.which("code") or ""
    return _first_file([
        r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
        r"%ProgramFiles%\Microsoft VS Code\Code.exe",
        r"%ProgramFiles(x86)%\Microsoft VS Code\Code.exe",
        # "code" on the PATH is bin\code.cmd, next to the real program.
        os.path.join(os.path.dirname(os.path.dirname(on_path)), "Code.exe"),
    ]) or on_path or None


# ==================================================
# ACTIONS
# ==================================================

def _open_url(url):
    """Open a web address in the browser set as default in Windows."""
    browser.page_changed()
    return webbrowser.open(url, new=2)


def _press_key(virtual_key, times=1):
    for _ in range(times):
        ctypes.windll.user32.keybd_event(virtual_key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(virtual_key, 0, 2, 0)


def _app_name(name):
    name = str(name).lower().strip()
    return APP_ALIASES.get(name, name)


def _windows_of(name, real=""):
    try:
        return open_windows.find(name, PROGRAMS.get(name, ""), real)
    except (AttributeError, OSError) as error:  # not on Windows, or not allowed
        print(f"\n[WINDOWS] {error!r}")
        return []


def is_app(name):
    """Whether this is surely the name of an app."""
    name = _app_name(name)
    return name in APPLICATIONS or apps.find(name, sure=True) is not None


def open_application(name, new_window=False):
    """Go to the app if it is already open. Otherwise start it."""

    name = _app_name(name)
    found = None if name in APPLICATIONS else apps.find(name)

    windows = [] if new_window is True else _windows_of(name, found[0] if found else "")
    if windows:
        label = found[0] if found else name
        if open_windows.show(windows[0]):
            return ActionResult(True, f"Here's {label}.")
        return ActionResult(
            False, f"{label} is already open, but Windows wouldn't let me bring it to the front."
        )

    if name not in APPLICATIONS:
        if not found:
            return ActionResult(False, f"I couldn't find an app called {name} in your Start menu.")
        try:
            apps.start(found[1])
        except OSError:
            return ActionResult(False, f"Windows couldn't open {found[0]}.")
        return ActionResult(True, f"Opened {found[0]}.")

    if name == "vs code":
        path = find_vscode()
        if not path:
            return ActionResult(False, "I couldn't find VS Code on your laptop.")
        if path.lower().endswith((".cmd", ".bat")):
            subprocess.Popen(["cmd", "/c", path])
        else:
            subprocess.Popen([path])
    elif name == "chrome":
        path = find_chrome()
        if not path:
            return ActionResult(False, "I couldn't find Chrome on your laptop.")
        subprocess.Popen([path])
    else:
        try:
            os.startfile(APPLICATIONS[name])
        except OSError:
            return ActionResult(False, f"I couldn't open {name}. It may not be installed.")

    return ActionResult(True, f"Opened {name}.")


def close_application(name, confirmed=False):
    name = _app_name(name)

    if open_windows.is_terminal(name):
        return ActionResult(False, f"I don't close {name}, because I may be running in it.")

    found = None if name in PROGRAMS else apps.find(name)
    label = found[0] if found else name
    windows = _windows_of(name, found[0] if found else "")

    if not windows:
        return ActionResult(False, f"{label} isn't open.")

    if not confirmed:
        what = f"every {label} window" if len(windows) > 1 else label
        warning = " I'm running inside it, so that closes me too." \
            if open_windows.contains_arvis(windows) else ""
        return ActionResult(
            False, f"That closes {what}.{warning} Say yes to confirm.",
            needs_confirmation=True
        )

    if open_windows.close(windows):
        return ActionResult(True, f"Closed {label}.")
    return ActionResult(
        True, f"I've asked {label} to close, but it's still open. "
        "It may be asking you to save something."
    )


def resolve_website(site):
    """Turn a known name or a web address into a safe URL, or None."""
    site = str(site).strip()
    known = WEBSITES.get(site.lower())
    if known:
        return known

    url = site if "://" in site else "https://" + site
    if re.search(r"\s", url):
        return None

    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return None

    if parts.scheme.lower() not in ("http", "https"):
        return None
    if not re.fullmatch(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", host):
        return None
    return url


def open_website(site):
    url = resolve_website(site)
    if not url:
        return ActionResult(False, f"I don't know the web address for {site}.")
    if _open_url(url):
        return ActionResult(True, f"Opened {site}.")
    return ActionResult(False, "I couldn't open a browser.")


def search_youtube(query):
    query = str(query).strip()
    if not query:
        return ActionResult(False, "What should I search for?")
    if _open_url("https://www.youtube.com/results?search_query=" + quote_plus(query)):
        return ActionResult(True, f"Here's YouTube for {query}.")
    return ActionResult(False, "I couldn't open a browser.")


def web_search(query):
    query = str(query).strip()
    if not query:
        return ActionResult(False, "What would you like me to search for?")
    if _open_url("https://www.google.com/search?q=" + quote_plus(query)):
        return ActionResult(True, f"Searched Google for {query}.")
    return ActionResult(False, "I couldn't open a browser for that search.")


def look_up(query, news=False):
    """Read search results, so ARVIS can answer instead of opening a browser."""
    query = str(query).strip()
    if not query:
        return ActionResult(False, "What would you like me to look up?")
    found = web_info.search(query, news=news is True)
    if not found:
        return ActionResult(False, "I couldn't find anything online just now.")
    return ActionResult(True, "I looked that up.", private_text=found)


def get_weather(place=""):
    place = str(place).strip() or SETTINGS["city"].strip()
    if not place:
        return ActionResult(
            False, "Which city? Say, for example, what's the weather in Delhi. "
            "You can save your city in Settings."
        )
    try:
        report = web_info.weather(place)
    except (OSError, ValueError, KeyError) as error:
        print(f"\n[WEATHER] {error!r}")
        return ActionResult(False, "I couldn't reach the weather service just now.")
    if report is None:
        return ActionResult(False, f"I couldn't find a place called {place}.")
    return ActionResult(True, report)


def open_folder(name):
    name = str(name).lower().strip()
    if name == "screenshots":
        target = screenshots_folder()
        os.makedirs(target, exist_ok=True)
    elif name in FOLDERS:
        target = FOLDERS[name]
    else:
        return ActionResult(False, f"I don't have a shortcut to {name}.")
    subprocess.Popen(["explorer.exe", target])
    return ActionResult(True, f"Opened your {name} folder.")


def change_volume(direction, percent=10):
    direction = str(direction).lower().strip()
    if direction == "set":
        # Windows has no key for this, so go to zero and count up from there.
        steps = max(0, min(100, int(percent))) // 2
        _press_key(VOLUME_KEYS["down"], times=50)
        _press_key(VOLUME_KEYS["up"], times=steps)
        return ActionResult(True, f"Volume is at {steps * 2} percent.")

    if direction not in VOLUME_KEYS:
        return ActionResult(False, "I can turn the volume up or down, set it, or mute it.")

    if direction in ("mute", "unmute"):
        # Windows only offers one key, which switches between the two.
        _press_key(VOLUME_KEYS[direction])
        return ActionResult(True, "Toggled mute.")

    percent = max(2, min(100, int(percent)))
    _press_key(VOLUME_KEYS[direction], times=percent // 2)  # one press = 2%
    return ActionResult(True, f"Volume {direction} by about {percent // 2 * 2} percent.")


def control_media(action):
    action = str(action).lower().strip()
    if action not in MEDIA_KEYS:
        return ActionResult(False, "I can play, pause, or skip tracks.")
    _press_key(MEDIA_KEYS[action])
    return ActionResult(True, {
        "play_pause": "Pressed play/pause.",
        "next": "Skipped to the next track.",
        "previous": "Went back a track.",
    }[action])


def change_brightness(level=None, change=0):
    try:
        level = laptop.set_brightness(level, change)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"\n[BRIGHTNESS] {error!r}")
        return ActionResult(False, "I can't change the brightness of this screen.")
    return ActionResult(True, f"Brightness is at {level} percent.")


def move_window(how):
    if how == "desktop":
        laptop.show_desktop()
        return ActionResult(True, "Here's your desktop.")
    if how not in ("minimise", "maximise"):
        return ActionResult(False, "I can minimise or maximise a window, or show the desktop.")
    if laptop.change_window(how):
        return ActionResult(True, "Done.")
    return ActionResult(False, "There's no window in front.")


def laptop_power(action, confirmed=False):
    """Only for the user's own words. The model can't use it."""

    if action == "lock":
        if laptop.lock():
            return ActionResult(True, "Locked.")
        return ActionResult(False, "Windows wouldn't let me lock the laptop.")
    if action == "cancel":
        if laptop.cancel_shut_down():
            return ActionResult(True, "Okay, the laptop stays on.")
        return ActionResult(False, "It wasn't about to shut down.")

    names = {"shut down": "shuts down", "restart": "restarts", "sleep": "puts to sleep"}
    if action not in names:
        return ActionResult(False, "I can lock, sleep, restart or shut down the laptop.")
    if not confirmed:
        return ActionResult(
            False, f"That {names[action]} the laptop. Say yes to confirm.",
            needs_confirmation=True
        )
    if action == "sleep":
        if laptop.sleep():
            return ActionResult(True, "Welcome back.")
        return ActionResult(False, "Windows wouldn't let me put the laptop to sleep.")
    if laptop.shut_down(restart=action == "restart"):
        return ActionResult(
            True, f"The laptop {names[action]} in {laptop.SHUTDOWN_SECONDS} seconds. "
            "Say cancel shut down to stop it."
        )
    return ActionResult(False, "Windows wouldn't let me do that.")


def tell_time(what="time"):
    now = datetime.now()
    if what == "date":
        return ActionResult(True, f"It's {now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}.")
    return ActionResult(True, f"It's {now.strftime('%I:%M %p').lstrip('0')}.")


def battery_level():
    battery = psutil.sensors_battery() if psutil else None
    if not battery:
        return ActionResult(False, "I can't see a battery.")
    text = f"The battery is at {battery.percent:.0f} percent"
    if battery.power_plugged:
        return ActionResult(True, text + ", and it's plugged in.")
    if 0 < battery.secsleft < 86400:
        minutes = battery.secsleft // 60
        text += f", with about {reminder_tools.describe_duration(max(1, minutes))} left"
    return ActionResult(True, text + ".")


def list_abilities():
    return ActionResult(
        True, "I can open and close apps, websites, folders and projects. I can play music, "
        "change the volume and brightness, set timers and reminders, take screenshots, and "
        "tell you the weather or the news. In your browser I can click, scroll, type and "
        "switch tabs. Say write this down, and I'll type what you say in any app. "
        "I can also look at your screen, explain what you copied, remember "
        "things, and follow your hand with the camera. Or just ask me anything."
    )


def system_status():
    if psutil is None:
        return ActionResult(False, "I need the psutil package to check that.")
    text = (
        f"CPU is at {psutil.cpu_percent(interval=0.3):.0f} percent and "
        f"memory is at {psutil.virtual_memory().percent:.0f} percent."
    )
    battery = psutil.sensors_battery()
    if battery:
        state = "charging" if battery.power_plugged else "on battery"
        text += f" Battery is at {battery.percent:.0f} percent, {state}."
    return ActionResult(True, text)


# ==================================================
# SCREENSHOTS
# ==================================================

def pictures_folder():
    """The real Pictures folder, even when OneDrive has moved it."""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        ) as key:
            return os.path.expandvars(winreg.QueryValueEx(key, "My Pictures")[0])
    except (ImportError, OSError):
        return os.path.join(os.path.expanduser("~"), "Pictures")


def screenshots_folder():
    return os.path.join(pictures_folder(), "ARVIS Screenshots")


# The window moves itself out of the way through these. Set by the desktop app.
before_look = None
after_look = None


def take_screenshot():
    from PIL import ImageGrab

    try:
        if before_look:
            before_look()
        image = ImageGrab.grab(all_screens=True)
    except OSError:
        return ActionResult(False, "Windows wouldn't let me capture the screen.")
    finally:
        if after_look:
            after_look()

    folder = screenshots_folder()
    os.makedirs(folder, exist_ok=True)
    name = datetime.now().strftime("Screenshot %Y-%m-%d %H-%M-%S-%f")[:-3] + ".png"
    image.save(os.path.join(folder, name))
    return ActionResult(True, "Screenshot saved in your ARVIS Screenshots folder.")


# Groq limits the size of a request, so the picture is kept well below that.
MAX_IMAGE_SIDE = 1920
MAX_IMAGE_BYTES = 2_500_000


def look_at_screen():
    """Capture the main screen for the vision model. Nothing is saved."""
    from PIL import ImageGrab

    try:
        if before_look:
            before_look()
        image = ImageGrab.grab()
    except OSError:
        return ActionResult(False, "Windows wouldn't let me see the screen.")
    finally:
        if after_look:
            after_look()

    image = image.convert("RGB")
    image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))

    for quality in (90, 75, 50, 25):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality)
        if buffer.tell() <= MAX_IMAGE_BYTES:
            break

    data = base64.b64encode(buffer.getvalue()).decode("ascii")
    return ActionResult(
        True, "I looked at the screen.", image="data:image/jpeg;base64," + data
    )


# ==================================================
# MEMORY
# ==================================================

def remember_fact(fact):
    fact = " ".join(str(fact).split()).rstrip(". ")

    if not fact:
        return ActionResult(False, "What should I remember?")
    if len(fact) > memory_tools.MAX_LENGTH:
        return ActionResult(False, "That's too long for me to remember. Give me the short version.")
    if _SECRETS.search(fact) or re.search(
        r"\b(?:password|passcode|pin|cvv|otp)\b.{0,20}\b(?:is|are)\b", fact, re.IGNORECASE
    ):
        return ActionResult(
            False, "I don't save passwords or keys, because my memory is sent to Groq."
        )
    if any(item["fact"].lower() == fact.lower() for item in MEMORY.facts):
        return ActionResult(True, "I already remember that.")
    if len(MEMORY.facts) >= memory_tools.MAX_FACTS:
        return ActionResult(False, "My memory is full. Ask me to forget something first.")

    MEMORY.add(fact)
    return ActionResult(True, f"Got it. I'll remember: {fact}.")


def list_memories():
    if not MEMORY.facts:
        return ActionResult(True, "I haven't saved anything about you yet.")
    return ActionResult(
        True, "Here's what I remember. " + " ".join(f"{i['fact']}." for i in MEMORY.facts)
    )


def forget_fact(about, confirmed=False):
    if not MEMORY.facts:
        return ActionResult(False, "I haven't saved anything about you yet.")

    if str(about).lower().strip() in ("all", "everything"):
        if not confirmed:
            return ActionResult(
                False, "That erases everything I remember about you. Say yes to confirm.",
                needs_confirmation=True
            )
        MEMORY.remove(list(MEMORY.facts))
        return ActionResult(True, "Done. I've forgotten everything I had saved.")

    matches = MEMORY.find(about)
    if not matches:
        return ActionResult(False, f"I don't remember anything about {about}.")
    if len(matches) > 1:
        return ActionResult(
            False, "Which one? " + " ".join(f"{i['fact']}." for i in matches[:5])
        )
    MEMORY.remove(matches)
    return ActionResult(True, f"Forgotten: {matches[0]['fact']}.")


# ==================================================
# YOUTUBE
# ==================================================

def find_youtube_video(query):
    """Return the first video ID in YouTube's search results, or None."""
    request = urllib.request.Request(
        "https://www.youtube.com/results?search_query=" + quote_plus(query),
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            page = response.read(4_000_000).decode("utf-8", "replace")
    except (OSError, ValueError) as error:
        print("\n[YOUTUBE]", error)
        return None
    match = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', page)
    return match.group(1) if match else None


def play_youtube(query):
    query = str(query).strip()
    if not query:
        return ActionResult(False, "What should I play?")

    video = find_youtube_video(query)
    if video:
        url = "https://www.youtube.com/watch?v=" + video
        message = f"Playing {query} on YouTube."
    else:
        url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
        message = f"I couldn't pick a video, so I opened the YouTube results for {query}."

    if _open_url(url):
        return ActionResult(True, message)
    return ActionResult(False, "I couldn't open a browser.")


def play_spotify(query):
    query = str(query).strip()
    if not query:
        return ActionResult(False, "What should I play?")

    try:
        playing = spotify.play(query)
        if playing:
            if playing.lower() == "advertisement":
                return ActionResult(True, f"Spotify is playing an ad first, then {query}.")
            return ActionResult(True, f"Playing {playing} on Spotify.")
        os.startfile("spotify:search:" + quote(query, safe=""))
    except OSError:
        return ActionResult(
            False, "I couldn't open Spotify. It may not be installed. "
            f"I can play {query} on YouTube instead."
        )
    return ActionResult(
        False, f"I couldn't start it myself, so I opened the Spotify results for {query}."
    )


# ==================================================
# CONTROLLING THE BROWSER
# ==================================================

def _in_browser(action):
    """Explain what went wrong in words the user can act on."""

    def run(*args, **kwargs):
        if not SETTINGS["browser_control"]:
            return ActionResult(False, "Browser control is turned off in Settings.")
        try:
            return action(*args, **kwargs)
        except browser.NoBrowser:
            return ActionResult(False, "I can't see an open browser window.")
        except browser.PasswordBox:
            return ActionResult(False, "That's a password box, so you'll have to type it.")
        except browser.win.NotInFront:
            return ActionResult(False, "Another window got in the way, so I stopped.")

    return run


def _short(name):
    return name if len(name) <= 60 else name[:57].rsplit(" ", 1)[0] + "..."


@_in_browser
def click_item(target="", position=0, badge=False, confirmed=False):
    try:
        if confirmed:
            return ActionResult(True, f"Clicked {_short(browser.click_waiting())}.")
        name, clicked = browser.click(str(target), int(position), badge is True)
    except browser.NothingFound:
        wanted = f"number {position}" if badge else (
            "that many links" if position else str(target) or "that"
        )
        return ActionResult(
            False, f"I couldn't find {wanted} on the page. "
            "Say show numbers and I'll label everything I can click."
        )
    if clicked:
        return ActionResult(True, f"Clicked {_short(name) or 'the box'}.")
    return ActionResult(
        False, f"That clicks {_short(name)}. Say yes to confirm.", needs_confirmation=True
    )


@_in_browser
def show_numbers():
    try:
        count = browser.show_numbers()
    except browser.NothingFound:
        return ActionResult(False, "I can't find anything to click on this page.")
    return ActionResult(True, f"I found {count}. Say click and a number.")


@_in_browser
def scroll_page(direction="down", amount="normal"):
    if direction not in ("up", "down", "top", "bottom"):
        return ActionResult(False, "I can scroll up, down, to the top or to the bottom.")
    browser.scroll(direction, {"little": 2, "lot": 15}.get(amount, 6))
    return ActionResult(True, "Scrolled." if direction in ("up", "down")
                        else f"This is the {direction}.")


@_in_browser
def search_page(text):
    text = str(text).strip()
    if not text:
        return ActionResult(False, "What should I search for?")
    try:
        browser.search(text)
    except browser.NothingFound:
        return ActionResult(False, "I couldn't find a search box on this page.")
    return ActionResult(True, f"Searched this site for {_short(text)}.")


@_in_browser
def type_in_page(text):
    if not str(text).strip():
        return ActionResult(False, "What should I type?")
    try:
        browser.type_text(text)
    except browser.NothingFound:
        return ActionResult(False, "Click a text box first, then tell me what to type.")
    return ActionResult(True, "Typed it.")


def type_here(text):
    """Type into the app the user is in. The model can't do this."""
    try:
        dictation.type_once(text)
    except dictation.Wait as reason:
        return ActionResult(False, f"{reason}.")
    return ActionResult(True, "Typed it.")


# Enter can send or buy something, so only the user can ask for it directly.
BROWSER_KEYS = [name for name in browser.SHORTCUTS if name != "enter"]


@_in_browser
def browser_key(action):
    if action not in BROWSER_KEYS:
        return ActionResult(False, "I don't have a shortcut for that.")
    browser.shortcut(action)
    return ActionResult(True, "Done.")


def _which_tab(name, number):
    name = re.sub(r"\s+tab$", "", str(name).strip(), flags=re.IGNORECASE)
    if number == -1:
        return name, number, "the last tab"
    return name, number, f"tab {number}" if number else f"the {_short(name)} tab"


# Tab titles can be private, so these answers only repeat the user's words.

@_in_browser
def go_to_tab(name="", number=0):
    name, number, label = _which_tab(name, int(number))
    try:
        browser.go_to_tab(name, number)
    except browser.NothingFound:
        return ActionResult(False, f"I couldn't find {label}.")
    return ActionResult(True, f"Here's {label}.")


@_in_browser
def close_tab(name="", number=0):
    name, number, label = _which_tab(name, int(number))
    if not name and not number:
        browser.shortcut("close tab")
        return ActionResult(True, "Closed this tab.")
    try:
        browser.close_tab(name, number)
    except browser.NothingFound:
        return ActionResult(False, f"I couldn't find {label}.")
    return ActionResult(True, f"Closed {label}.")


@_in_browser
def close_tabs(which, confirmed=False):
    which = str(which).strip()
    if which.lower() in ("all", "others"):
        which = which.lower()
    try:
        if confirmed:
            count = browser.close_chosen()
            return ActionResult(True, f"Closed {count} tab{'s' if count > 1 else ''}.")
        count = browser.choose_tabs(which)
    except browser.NothingFound:
        return ActionResult(False, "I couldn't find any tabs like that.")
    what = {"all": "every tab in this window", "others": "every tab except this one"}.get(
        which, f"the {_short(which)} tabs")
    return ActionResult(
        False, f"That closes {what}, {count} in total. Say yes to confirm.",
        needs_confirmation=True
    )


@_in_browser
def press_enter():
    browser.shortcut("enter")
    return ActionResult(True, "Pressed Enter.")


# ==================================================
# HAND GESTURES
# ==================================================

# Set by the window: stops ARVIS talking.
stop_talking = None


def _gesture(name, amount):
    """Everything a hand can do. Returns what to show on the screen."""

    if name in ("move", "click"):
        browser.win.point(*amount)
        if name == "move":
            return None
        browser.win.click_here()
        browser.hide_numbers()
        return "Click!"

    if name == "scroll" and hands.mouse:
        browser.win.roll_here(amount)
        return "Scrolling up" if amount > 0 else "Scrolling down"

    if name == "scroll":
        win = browser.win
        if win.own_window_in_front():
            # Coming from ARVIS's own window, the browser is what they mean.
            window = win.find_window(browser.BROWSERS)
            if window is None:
                return "Open something to scroll"
            try:
                win.bring_to_front(window, browser.BROWSERS)
            except win.NotInFront:
                return "Click on the window to scroll"
        window = win.front_window()
        if not window:
            return "Click on the window to scroll"
        win.roll(window, amount)
        browser.hide_numbers()
        return "Scrolling up" if amount > 0 else "Scrolling down"

    if name == "next":
        # A key press, so only if a browser is really in front.
        try:
            browser.win.press(browser.BROWSERS, *browser.SHORTCUTS["next tab"])
        except browser.win.NotInFront:
            return "Click on your browser first"
        browser.hide_numbers()
        return "Next tab"

    if name == "volume":
        direction = "up" if amount > 0 else "down"
        _press_key(VOLUME_KEYS[direction], times=min(abs(amount), 10))
        return f"Volume {direction}"

    if name == "pause":
        _press_key(MEDIA_KEYS["play_pause"])
        return "Play / pause"

    if name == "stop" and stop_talking and stop_talking():
        return "Stopped talking"
    return None


def hand_control(on=None):
    """Turn the camera on or off. Without a choice, switch it."""

    if on is None:
        on = not hands.is_on()
    if not on:
        hands.mouse = False
        if hands.turn_off():
            return ActionResult(True, "Hand control is off, and so is the camera.")
        return ActionResult(False, "The camera is still closing. Give it a few seconds.")

    try:
        ready = hands.turn_on(
            _gesture, int(SETTINGS["camera"]), SETTINGS["hand_control_minutes"])
    except hands.CameraProblem:
        return ActionResult(
            False, "I can't use the camera. Close other apps that use it, open its "
            "cover, and check that Windows lets desktop apps use the camera."
        )
    except ImportError:
        return ActionResult(
            False, "Hand control needs one more install. Run the pip install "
            "command from the README, then restart me."
        )
    except (OSError, ValueError):
        return ActionResult(False, "I couldn't download the hand model. Check your internet.")
    if not ready:
        return ActionResult(True, "Hand control is still starting. Watch for its label.")
    return ActionResult(
        True, "The camera is on. One finger scrolls up, two fingers scroll down, "
        "and an open palm pauses."
    )


def finger_mouse(on=None):
    """Let the fingertip move the pointer. Turning it off keeps the gestures."""

    if on is None:
        on = not hands.is_pointing()
    if not on:
        hands.mouse = False
        if hands.is_on():
            return ActionResult(True, "Finger mouse is off. The usual hand gestures are back.")
        return ActionResult(True, "Finger mouse is off.")

    hands.mouse = True
    result = hand_control(True)
    if not result.ok:
        hands.mouse = False
        return result
    return ActionResult(
        True, "Point with one finger to move the pointer, and touch it with your "
        "thumb to click."
    )


def camera_off():
    return hand_control(False)


# ==================================================
# PROJECTS
# ==================================================

_PROJECT_SIGNS = (
    ".git", ".vscode", "package.json", "requirements.txt", "pyproject.toml",
    "main.py", "pom.xml", "index.html"
)


def _squash(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _subfolders(path):
    try:
        with os.scandir(path) as entries:
            return [
                entry.path for entry in entries
                if not entry.name.startswith((".", "$")) and entry.is_dir()
            ]
    except OSError:
        return []


def list_projects():
    """Map a simplified name to the matching project folders."""
    home = os.path.expanduser("~")
    places = [home]
    for base in (home, os.path.join(home, "OneDrive")):
        for name in ("Desktop", "Documents", "Projects", "source/repos", "code", "dev", "GitHub"):
            places.append(os.path.join(base, name))
    places += [os.path.expanduser(str(p)) for p in SETTINGS["project_folders"]]

    found = {}
    for place in places:
        folders = _subfolders(place)
        if place != home:
            # Also look one level deeper, for folders that group projects.
            for folder in list(folders):
                if not _looks_like_project(folder):
                    folders += _subfolders(folder)
        for folder in folders:
            if _looks_like_project(folder):
                paths = found.setdefault(_squash(os.path.basename(folder)), [])
                path = os.path.normpath(folder)
                if path not in paths:
                    paths.append(path)
    return found


def _looks_like_project(folder):
    return any(os.path.exists(os.path.join(folder, sign)) for sign in _PROJECT_SIGNS)


def open_project(name):
    wanted = _squash(name)
    if not wanted:
        return ActionResult(False, "Which project?")

    nicknames = {_squash(k): str(v) for k, v in SETTINGS["projects"].items()}

    if wanted in nicknames:
        paths = [os.path.expanduser(nicknames[wanted])]
        if not os.path.isdir(paths[0]):
            return ActionResult(False, f"The folder saved for {name} doesn't exist any more.")
    else:
        projects = list_projects()
        if wanted in projects:
            keys = [wanted]
        else:
            keys = [key for key in projects if len(wanted) > 2 and key.startswith(wanted)]
            keys = keys or difflib.get_close_matches(wanted, projects, n=1, cutoff=0.8)
        paths = [path for key in keys for path in projects[key]]

    if not paths:
        return ActionResult(
            False, f"I couldn't find a project called {name}. "
                   "You can add it to arvis_settings.json."
        )
    if len(paths) > 1:
        choices = ", ".join(
            f"{os.path.basename(p)} in {os.path.basename(os.path.dirname(p))}" for p in paths[:4]
        )
        return ActionResult(False, f"I found more than one: {choices}. Which one?")

    code = find_vscode()
    if not code:
        return ActionResult(False, "I couldn't find VS Code on your laptop.")
    if code.lower().endswith((".cmd", ".bat")):
        return ActionResult(False, "I found VS Code's shortcut but not the program itself.")
    subprocess.Popen([code, paths[0]])
    return ActionResult(True, f"Opened {os.path.basename(paths[0])} in VS Code.")


# ==================================================
# TIMERS AND REMINDERS
# ==================================================

def set_reminder(message="", minutes=None, at=None):
    message = " ".join(str(message or "").split())[:200].rstrip(".!? ")

    if at:
        try:
            due = reminder_tools.next_time(str(at))
        except ValueError:
            return ActionResult(False, "I didn't understand that time.")
        if not 0 < due - time.time() <= reminder_tools.MAX_MINUTES * 60:
            return ActionResult(False, "That has to be within the next 30 days.")
        when = reminder_tools.describe_time(due)
        length = None
    else:
        minutes = float(minutes or 0)
        if not 0 < minutes <= reminder_tools.MAX_MINUTES:
            return ActionResult(False, "Tell me when, up to 30 days from now.")
        due = time.time() + minutes * 60
        length = reminder_tools.describe_duration(minutes)
        when = f"in {length}"

    if message:
        REMINDERS.add(due, f"Reminder: {message}.")
        return ActionResult(True, f"Okay, I'll remind you {when}: {message}.")

    REMINDERS.add(
        due, f"Time's up. Your timer for {length} is done." if length
        else f"This is your alarm, set {when}."
    )
    return ActionResult(True, f"Timer set for {length}." if length else f"Alarm set {when}.")


def _reminder_summary():
    lines = [
        f"{reminder_tools.describe_time(item['due'])}, {item['message']}"
        for item in REMINDERS.items[:5]
    ]
    return " ".join(line[0].upper() + line[1:] for line in lines)


def list_reminders():
    if not REMINDERS.items:
        return ActionResult(True, "You have no timers or reminders.")
    return ActionResult(True, _reminder_summary())


def cancel_reminder(which=""):
    which = str(which or "").lower().strip()
    items = REMINDERS.items

    if not items:
        return ActionResult(False, "You have no timers or reminders.")
    if which == "all":
        matches = list(items)
    elif which:
        matches = [item for item in items if which in item["message"].lower()]
    else:
        matches = list(items)

    if not matches:
        return ActionResult(False, f"I couldn't find a reminder about {which}.")
    if len(matches) > 1 and which != "all":
        return ActionResult(False, "You have more than one. " + _reminder_summary())

    REMINDERS.remove(matches)
    return ActionResult(True, "Cancelled." if len(matches) == 1 else "Cancelled all of them.")


# ==================================================
# MODES
# ==================================================

def start_mode(name):
    name = str(name).lower().strip()
    mode = SETTINGS["modes"].get(name)
    if mode is None:
        return ActionResult(False, f"I don't have a {name} mode.")

    def listed(key):
        value = mode.get(key) or []
        return value if isinstance(value, list) else [value]

    steps = [("open_application", {"name": app}) for app in listed("apps")]
    steps += [("open_website", {"site": site}) for site in listed("websites")]
    for direction in ("up", "down"):
        if mode.get("volume_" + direction):
            steps.append(("change_volume", {
                "direction": direction, "percent": mode["volume_" + direction]
            }))

    problems = [r.message for r in (execute_action(*step) for step in steps) if not r.ok]
    text = f"{name.capitalize()} mode is on."

    if mode.get("minutes"):
        minutes = float(mode["minutes"])
        if 0 < minutes <= reminder_tools.MAX_MINUTES:
            REMINDERS.add(
                time.time() + minutes * 60,
                str(mode.get("message") or f"{name.capitalize()} mode is over.")
            )
            text += f" I'll tell you in {reminder_tools.describe_duration(minutes)}."
        else:
            problems.append("Its timer length isn't valid.")

    return ActionResult(not problems, " ".join([text] + problems))


# ==================================================
# CLIPBOARD
# ==================================================

CLIPBOARD_LIMIT = 4000

_SECRETS = re.compile(
    r"gsk_\w{10}|\bsk-[\w-]{10}|gh[pousr]_\w{10}|github_pat_\w{10}|AKIA[0-9A-Z]{12}"
    r"|AIza[\w-]{20}|xox[abprs]-\w|-----BEGIN [A-Z ]*PRIVATE KEY"
    r"|(?:password|passwd|secret|key|token)[\"']?\s*[=:]\s*[\"'][^\s\"']{6}"
    r"|^\s*(?:export\s+)?\w*(?:password|secret|key|token)=[^\s(]{6,}\s*$",
    re.IGNORECASE | re.MULTILINE
)


def read_clipboard():
    import pyperclip

    try:
        text = (pyperclip.paste() or "").strip()
    except pyperclip.PyperclipException:
        return ActionResult(False, "I couldn't read the clipboard. Try copying it again.")

    if not text:
        return ActionResult(False, "There's no text on your clipboard. Copy something first.")
    if _SECRETS.search(text):
        return ActionResult(
            False, "That looks like it contains a password or key, so I didn't send it."
        )
    if len(text) > CLIPBOARD_LIMIT:
        text = text[:CLIPBOARD_LIMIT] + "\n[The rest was too long and was left out.]"
    return ActionResult(True, "I read what you copied.", private_text=text)


# ==================================================
# ACTION LIST FOR THE LANGUAGE MODEL
# ==================================================

ACTIONS = {
    "open_application": open_application,
    "close_application": close_application,
    "open_website": open_website,
    "web_search": web_search,
    "look_up": look_up,
    "get_weather": get_weather,
    "open_folder": open_folder,
    "change_volume": change_volume,
    "change_brightness": change_brightness,
    "move_window": move_window,
    "laptop_power": laptop_power,
    "tell_time": tell_time,
    "battery_level": battery_level,
    "list_abilities": list_abilities,
    "search_youtube": search_youtube,
    "control_media": control_media,
    "system_status": system_status,
    "take_screenshot": take_screenshot,
    "play_youtube": play_youtube,
    "play_spotify": play_spotify,
    "click_item": click_item,
    "show_numbers": show_numbers,
    "scroll_page": scroll_page,
    "search_page": search_page,
    "type_in_page": type_in_page,
    "browser_key": browser_key,
    "go_to_tab": go_to_tab,
    "close_tab": close_tab,
    "close_tabs": close_tabs,
    "press_enter": press_enter,
    "type_here": type_here,
    "hand_control": hand_control,
    "camera_off": camera_off,
    "finger_mouse": finger_mouse,
    "open_project": open_project,
    "set_reminder": set_reminder,
    "list_reminders": list_reminders,
    "cancel_reminder": cancel_reminder,
    "start_mode": start_mode,
    "read_clipboard": read_clipboard,
    "look_at_screen": look_at_screen,
    "remember_fact": remember_fact,
    "list_memories": list_memories,
    "forget_fact": forget_fact,
}


def _tool(name, description, properties=None, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": list(required),
            },
        },
    }


TOOLS = [
    _tool("open_application",
          "Open any app installed on the user's laptop, or go to it if it is open.",
          {"name": {"type": "string", "description": "e.g. 'Discord' or 'VS Code'"},
           "new_window": {"type": "boolean",
                          "description": "True only if they ask for another window"}},
          ["name"]),
    _tool("close_application",
          "Close any open app. The user is asked to confirm before it happens.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("open_website", "Open a website in the browser.",
          {"site": {"type": "string",
                    "description": "A domain or full address, e.g. youtube.com"}},
          ["site"]),
    _tool("web_search",
          "Show Google results in the user's browser. You cannot read them. "
          "Use only when the user asks to open or show a search.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("look_up",
          "Search the web and read the results, to answer a question yourself. "
          "Use it for news, sports, prices, releases and anything recent or that "
          "you aren't sure about. Not for things you know well. Call it on its own.",
          {"query": {"type": "string", "description": "A short web search"},
           "news": {"type": "boolean", "description": "True for current events"}},
          ["query"]),
    _tool("get_weather", "Get the weather now, today and tomorrow.",
          {"place": {"type": "string",
                     "description": "A city. Leave out for the user's own city."}}),
    _tool("open_folder", "Open one of the user's folders.",
          {"name": {"type": "string", "enum": list(FOLDERS)}}, ["name"]),
    _tool("change_volume", "Turn the volume up or down, set it, or toggle mute.",
          {"direction": {"type": "string", "enum": ["set", *VOLUME_KEYS]},
           "percent": {"type": "integer",
                       "description": "The new level for set. Otherwise how much to "
                                      "change it by. Default 10."}},
          ["direction"]),
    _tool("change_brightness", "Change how bright the laptop's screen is.",
          {"level": {"type": "integer", "description": "The new level, 5-100"},
           "change": {"type": "integer",
                      "description": "Or how much to change it by, e.g. -20"}}),
    _tool("move_window", "Minimise or maximise the window in front, or show the desktop.",
          {"how": {"type": "string", "enum": ["minimise", "maximise", "desktop"]}}, ["how"]),
    _tool("control_media", "Play, pause or skip whatever is playing.",
          {"action": {"type": "string", "enum": list(MEDIA_KEYS)}}, ["action"]),
    _tool("system_status", "Get current CPU, memory and battery levels."),
    _tool("take_screenshot",
          "Save a screenshot when the user asks for one. You cannot see it."),
    _tool("play_spotify",
          "Play a song, artist, album or playlist in the Spotify app. Use this "
          "for music unless the user mentions YouTube or a video.",
          {"query": {"type": "string",
                     "description": "Song and artist, e.g. 'Believer Imagine Dragons'"}},
          ["query"]),
    _tool("play_youtube", "Find a song or video on YouTube and play it.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("open_project", "Open one of the user's coding projects in VS Code.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("set_reminder",
          "Set a timer or reminder. Give either minutes or at.",
          {"message": {"type": "string",
                       "description": "What to remind about. Leave out for a plain timer."},
           "minutes": {"type": "number", "description": "Minutes from now"},
           "at": {"type": "string",
                  "description": "24-hour local time, HH:MM for the next time it is "
                                 "then, or YYYY-MM-DD HH:MM for another day"}}),
    _tool("list_reminders", "List the timers and reminders that are set."),
    _tool("cancel_reminder", "Cancel a timer or reminder.",
          {"which": {"type": "string",
                     "description": "A word from the reminder, or 'all'"}}),
    _tool("read_clipboard",
          "Read the text the user has copied. Use only when they refer to "
          "something they copied, or say 'explain this' without mentioning "
          "their screen."),
    _tool("look_at_screen",
          "See the user's screen and answer their question about it. Use only "
          "when they ask about something they are looking at, such as an error "
          "or a page. Call it on its own."),
    _tool("remember_fact",
          "Save a fact for good. Use when the user asks you to remember "
          "something, or tells you a lasting fact about themselves such as a "
          "preference or project. Tell them you saved it. Never save passwords.",
          {"fact": {"type": "string", "description": "One short sentence, in the "
                    "user's words, e.g. 'My favourite language is Python'"}},
          ["fact"]),
    _tool("camera_off", "Turn off the camera and hand gesture control."),
    _tool("list_memories", "List every saved fact about the user."),
    _tool("forget_fact", "Erase a saved fact.",
          {"about": {"type": "string",
                     "description": "Words from the fact, or 'everything'"}}, ["about"]),
]

# The model may not use these, even if it asks. Only the user's own words can.
USER_ONLY = {"press_enter", "type_here", "hand_control", "finger_mouse", "laptop_power"}

if SETTINGS["browser_control"]:
    TOOLS += [
        _tool("click_item",
              "Click a link, button or box on the page open in the user's browser. "
              "Give either the words on it, or its position among the results.",
              {"target": {"type": "string", "description": "Words on it, e.g. 'Sign in'"},
               "position": {"type": "integer",
                            "description": "3 for the third link, -1 for the last"}}),
        _tool("show_numbers",
              "Label everything clickable on the page with numbers, so the user "
              "can say which one. Use it when they can't name what to click."),
        _tool("scroll_page", "Scroll the page open in the user's browser.",
              {"direction": {"type": "string", "enum": ["up", "down", "top", "bottom"]},
               "amount": {"type": "string", "enum": ["little", "normal", "lot"]}},
              ["direction"]),
        _tool("search_page",
              "Search inside the website that is open now, such as YouTube or "
              "Amazon, with its own search box. For Google, use web_search.",
              {"text": {"type": "string"}}, ["text"]),
        _tool("type_in_page",
              "Type into the text box selected in the browser. Click it first. "
              "This does not send or submit anything.",
              {"text": {"type": "string"}}, ["text"]),
        _tool("go_to_tab",
              "Switch to a tab that is already open in the browser. Give words "
              "from its title, or its number from the left.",
              {"name": {"type": "string", "description": "e.g. 'YouTube'"},
               "number": {"type": "integer", "description": "-1 for the last"}}),
        _tool("close_tab",
              "Close one browser tab. Without a name or number, the one in use.",
              {"name": {"type": "string"},
               "number": {"type": "integer", "description": "-1 for the last"}}),
        _tool("close_tabs",
              "Close several browser tabs. The user is asked to confirm.",
              {"which": {"type": "string",
                         "description": "'others', 'all', or words in their titles"}},
              ["which"]),
        _tool("browser_key", "Go back or forward, refresh, or manage browser tabs.",
              {"action": {"type": "string", "enum": BROWSER_KEYS}}, ["action"]),
    ]

if SETTINGS["modes"]:
    TOOLS.append(_tool(
        "start_mode", "Turn on one of the user's modes, such as study mode.",
        {"name": {"type": "string", "enum": list(SETTINGS["modes"])}}, ["name"]
    ))


def execute_action(name, arguments=None, confirmed=False):
    """Run one listed action. Never raises."""
    action = ACTIONS.get(name)
    if action is None:
        return ActionResult(False, f"There is no action called {name}.")

    arguments = dict(arguments or {})
    # Confirmation can only come from the user, never from the model.
    arguments.pop("confirmed", None)
    if confirmed and name in (
            "close_application", "forget_fact", "click_item", "close_tabs",
            "laptop_power"):
        arguments["confirmed"] = True

    try:
        result = action(**arguments)
        if result.needs_confirmation:
            result.action = (name, arguments)
        return result
    except Exception as error:
        print(f"\n[CONTROL ERROR] {name}: {error!r}")
        return ActionResult(False, "That didn't work. The details are in the console.")


# ==================================================
# INSTANT COMMANDS
# ==================================================
# Clear, common phrases run straight away without calling the language model.
# Anything else returns None, and the model decides what the user meant.

_LEAD = re.compile(
    r"^(?:(?:hey|ok|okay)\W+)?(?:jarvis|jervis|arvis)\b\W*"
    r"|^(?:please|can you|could you|would you|will you|also|and|now)\b\W*",
    re.IGNORECASE
)
_TAIL = re.compile(
    r"\W+(?:please|for me|right now)$|,\s*(?:jarvis|jervis|arvis)$", re.IGNORECASE
)
# "google is a good company" is a remark, not a search.
_NOT_A_QUERY = re.compile(
    r"^(?:is|was|are|were|has|have|had|does|did|will|can|just|and|or|your|my)\b",
    re.IGNORECASE
)
_SECOND_REQUEST = re.compile(
    r"\b(?:and|then)\s+(?:then\s+)?(?:open|close|launch|start|search|play|pause|"
    r"turn|mute|tell|show)\b",
    re.IGNORECASE
)


def clean_phrase(text):
    """Remove the name, polite words and end punctuation. Keeps the case."""
    text = text.strip()
    while True:
        shorter = text.strip().rstrip(".!?,").strip()
        shorter = _TAIL.sub("", _LEAD.sub("", shorter, count=1), count=1)
        if shorter == text:
            return text
        text = shorter


LOOK = re.compile(
    r"what(?:'s|\u2019s|s| is| does) (?:this|that|the) error(?: mean| about| here)?"
    r"|(?:look at|check|read|see|describe) (?:my|the) screen(?: .+)?"
    r"|what am i looking at"
    r"|(?:what|who|where|which|why|how|look|read|explain|summari[sz]e|help|solve|"
    r"check|describe|translate)\b.* (?:on|at) (?:my|the) screen(?: .+)?"
)

_UNITS = {"second": 1 / 60, "sec": 1 / 60, "minute": 1, "min": 1, "hour": 60, "hr": 60}
_LENGTH = r"(\d+(?:\.\d+)?)[\s-]*(second|sec|minute|min|hour|hr)s?"


_COUNTS = {word: number for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split()
)}
_TENS = {word: 10 * number for number, word in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2
)}
_NUMBER_WORDS = re.compile(
    rf"\b(?:({'|'.join(_TENS)})(?:[\s-]({'|'.join(list(_COUNTS)[1:10])}))?"
    rf"|({'|'.join(_COUNTS)}))\b(?=[\s-]+(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|"
    r"percent|a\.?m\b|p\.?m\b|o'?clock)|\s*$|\s*%)", re.IGNORECASE
)


def _digits(text):
    """Speech recognition often writes "five minutes". Only counts are changed."""

    def number(match):
        tens, ones, small = match.groups()
        if small:
            return str(_COUNTS[small.lower()])
        return str(_TENS[tens.lower()] + (_COUNTS[ones.lower()] if ones else 0))

    text = re.sub(r"\bhalf an hour\b", "30 minutes", text, flags=re.IGNORECASE)
    text = re.sub(r"\ban? (?=(?:minute|hour)\b)", "1 ", text, flags=re.IGNORECASE)
    return _NUMBER_WORDS.sub(number, text)


_DAY = r"today|tomorrow|tonight|in the (?:morning|afternoon|evening)|at night"
_AT = (rf"(?:(?P<before>{_DAY})\s+)?(?:at|for)\s+(?P<hour>\d{{1,2}})(?:[:.](?P<minute>\d\d))?"
       r"\s*(?P<half>[ap]\.?m\b\.?|o'?clock)?"
       rf"(?:\s+(?P<after>(?:tomorrow )?(?:{_DAY})))?")


def _clock_command(command):
    """Understand 'remind me at 5 pm to call mom' and 'wake me up at 7'."""
    match = None
    for pattern in (
        rf"remind me\s+{_AT}\s+(?:to|that|about)\s+(?P<message>.+)",
        rf"remind me\s+(?:to|that|about)\s+(?P<message>.+?)\s+{_AT}",
        rf"(?:set|start)\s+(?:an?\s+)?alarm\s+{_AT}",
        rf"(?P<wake>wake me(?: up)?)\s+{_AT}",
    ):
        match = re.fullmatch(pattern, command, re.IGNORECASE)
        if match:
            break
    else:
        return None

    said = match.groupdict()
    hour, minute = int(said["hour"]), int(said["minute"] or 0)
    half = (said["half"] or "").lower()[:1]
    day = f"{said['before'] or ''} {said['after'] or ''}".lower()
    if hour > 23 or minute > 59 or (half in ("a", "p") and not 1 <= hour <= 12):
        return None

    if half not in ("a", "p") and 1 <= hour <= 12:
        if "morning" in day or said.get("wake"):
            half = "a"
        elif re.search("afternoon|evening|night", day):
            half = "p"
    now = datetime.now()
    if half in ("a", "p"):
        hour = hour % 12 + (12 if half == "p" else 0)
    elif 1 <= hour <= 12 and not said["hour"].startswith("0"):
        if "tomorrow" in day:
            return None  # morning or evening? The model can ask.
        # Whichever comes first, as people mean it. The answer says which.
        if (hour % 12, minute) <= (now.hour, now.minute) < (hour % 12 + 12, minute):
            hour = hour % 12 + 12
        else:
            hour %= 12

    at = f"{hour:02}:{minute:02}"
    if "tomorrow" in day:
        at = f"{now + timedelta(days=1):%Y-%m-%d} {at}"
    return execute_action("set_reminder", {"at": at, "message": said.get("message") or ""})


def _reminder_command(command):
    """Understand simple timers such as 'remind me in 5 minutes to stretch'."""
    if _SECOND_REQUEST.search(command):
        return None
    command = _digits(command)
    result = _clock_command(command)
    if result:
        return result
    if re.fullmatch(
        r"(?:(?:what(?:'s|\u2019s| are| is)|show|list|tell me|check|do i have)(?: me)?(?: any)?"
        r"(?: (?:my|the|all))* )?(?:reminders|timers|alarms)(?: do i have)?"
        r"|what (?:reminders|timers|alarms) do i have", command, re.IGNORECASE
    ):
        return execute_action("list_reminders")
    for pattern, order in (
        (rf"(?:set|start)\s+(?:a\s+)?timer\s+(?:for|of)\s+{_LENGTH}", (1, 2, None)),
        (rf"(?:(?:set|start)\s+)?(?:a\s+)?{_LENGTH}\s+timer", (1, 2, None)),
        (rf"timer\s+(?:for\s+)?{_LENGTH}", (1, 2, None)),
        (rf"remind me in\s+{_LENGTH}\s+(?:to|that|about)\s+(.+)", (1, 2, 3)),
        (rf"remind me\s+(?:to|that|about)\s+(.+?)\s+in\s+{_LENGTH}", (2, 3, 1)),
    ):
        match = re.fullmatch(pattern, command, re.IGNORECASE)
        if match:
            number, unit, message = order
            return execute_action("set_reminder", {
                "minutes": float(match.group(number)) * _UNITS[match.group(unit).lower()],
                "message": match.group(message) if message else ""
            })
    return None


_WHEN = r"(?:\s+(?:like|outside|right now|now|today|tomorrow|for (?:today|tomorrow)))*"
WEATHER = re.compile(
    r"(?:(?:what|how)(?:'s|\u2019s|s| is)\s+|tell me\s+|check\s+|show me\s+)?"
    rf"(?:the\s+)?(?:weather|temperature|forecast){_WHEN}"
    rf"(?:\s+(?:in|at|for)\s+(?!(?:the|my|this|next)\b)([^\d]+?))?{_WHEN}"
)


_PLACES = {word: number for number, words in enumerate((
    ("first", "1st", "top"), ("second", "2nd"), ("third", "3rd"), ("fourth", "4th"),
    ("fifth", "5th"), ("sixth", "6th"), ("seventh", "7th"), ("eighth", "8th"),
    ("ninth", "9th"), ("tenth", "10th")
), 1) for word in words}
_PLACES["last"] = -1
_NUMBERS = {word: number for number, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1
)}
_KEY_PHRASES = {
    r"go back|(?:go to )?(?:the )?(?:previous|last) page": "back",
    r"go forward": "forward",
    r"(?:refresh|reload)(?: (?:the |this )?(?:page|tab|site))?": "refresh",
    r"(?:open )?(?:a )?new tab": "new tab",
    r"close (?:the |this )?tab": "close tab",
    r"(?:reopen|restore|open) (?:the |that )?(?:last |closed )+tab": "reopen tab",
    r"(?:go to (?:the )?)?next tab|switch tabs?": "next tab",
    r"(?:go to (?:the )?)?previous tab": "previous tab",
    r"zoom in": "zoom in", r"zoom out": "zoom out",
    r"(?:exit |leave |go )?full ?screen": "full screen",
    r"(?:press |hit )escape": "escape",
}


def _tab_command(lowered):
    """Understand things like 'go to the YouTube tab' and 'close tab 3'."""

    if _SECOND_REQUEST.search(lowered):
        return None

    match = re.fullmatch(
        r"close (?:(all)(?: (?:of )?(?:the |my )?(?:browser |open )?tabs)"
        r"|(?:all )?(?:the |my )?(other|others|rest)(?: of (?:the |my )?)?(?: ?tabs)?"
        r"|(?:all )?(?:the |my )?(.+?) tabs)", lowered
    )
    if match:
        which = "all" if match.group(1) else "others" if match.group(2) else match.group(3)
        if which == "all" or "tab" in lowered:
            return execute_action("close_tabs", {"which": which})

    match = re.fullmatch(
        r"(?:(close)|(?:go(?: back)? to|switch to|change to|open|show(?: me)?|take me to))"
        r" (?:the |my )?(?:tab (?:number )?(\w+)|(.+?) tab)", lowered
    ) or re.fullmatch(r"()tab (?:number )?(\w+)()", lowered)
    if not match:
        return None
    action = "close_tab" if match.group(1) else "go_to_tab"
    word = match.group(2)
    if word:
        number = int(word) if word.isdigit() else {**_NUMBERS, "to": 2, "too": 2, "for": 4}.get(word)
        return execute_action(action, {"number": number}) if number else None
    name = match.group(3)
    if name in _PLACES:
        return execute_action(action, {"number": _PLACES[name]})
    if name in ("current", "this", "that"):
        return execute_action(action) if action == "close_tab" else None
    if name in ("a", "another", "new", "a new", "next", "previous", "other"):
        return None
    return execute_action(action, {"name": name})


def _browser_command(command, lowered):
    """Understand things like 'click the third link' and 'scroll down'."""

    # "Tab" is often heard as "tap".
    command = re.sub(r"(?<=\w )tap(s?)\b(?! on\b)", r"tab\1", command, flags=re.IGNORECASE)
    lowered = command.lower()

    if re.fullmatch(r"keep scrolling|scroll more", lowered):
        return execute_action("scroll_page", {"direction": "down", "amount": "normal"})
    match = re.fullmatch(r"go (?:back )?to the (top|bottom)(?: of the page)?", lowered)
    if match:
        return execute_action("scroll_page", {"direction": match.group(1), "amount": "normal"})

    match = re.fullmatch(
        r"scroll(?: (?:the |this )?(?:page|down page))?(?: (?:to |all the way )?(?:the )?"
        r"(up|down|top|bottom))?(?: (?:by )?(a little|a bit|slightly|a lot|more|again))?",
        lowered
    )
    if match:
        amount = {"a little": "little", "a bit": "little", "slightly": "little",
                  "a lot": "lot"}.get(match.group(2), "normal")
        return execute_action("scroll_page", {
            "direction": match.group(1) or "down", "amount": amount})

    for pattern, key in _KEY_PHRASES.items():
        if re.fullmatch(pattern, lowered):
            return execute_action("browser_key", {"action": key})

    result = _tab_command(lowered)
    if result:
        return result

    if re.fullmatch(r"(?:show|label)(?: me)?(?: the| all)?(?: link)? (?:numbers|links)", lowered):
        return execute_action("show_numbers")
    if re.fullmatch(r"hide(?: the)? numbers", lowered):
        browser.hide_numbers()
        return ActionResult(True, "Okay.")
    if re.fullmatch(r"(?:press|hit) enter", lowered):
        return execute_action("press_enter")

    # Said with the number labels on screen.
    match = re.fullmatch(
        r"(?:(?:click|open|press|select)(?: on)? )?(?:the )?(?:number |link )*(\d{1,2}|[a-z]+)",
        lowered
    )
    if match and browser.numbers_are_showing():
        number = match.group(1)
        number = int(number) if number.isdigit() else _NUMBERS.get(number)
        if number:
            return execute_action("click_item", {"position": number, "badge": True})

    match = re.fullmatch(
        r"(?:click|open|play|press|select|go to)(?: on)? (?:the )?(\w+)"
        r"(?: (?:search|youtube|google))? (?:link|result|video|one|website|site|item)"
        r"(?: (?:on|in|from) .+)?", lowered
    )
    if match and match.group(1) in _PLACES:
        return execute_action("click_item", {"position": _PLACES[match.group(1)]})

    match = re.fullmatch(r"(?:click|tap)(?: on)? (?:the )?(.+)", command, re.IGNORECASE)
    if match and not _SECOND_REQUEST.search(command):
        return execute_action("click_item", {"target": match.group(1)})

    match = re.fullmatch(
        r"search (?:(?:on )?(?:this|the) (?:site|page|website)|here) for (.+)"
        r"|search (?:for )?(.+?) (?:here|(?:on|in) (?:this|the) (?:site|page|website))",
        command, re.IGNORECASE
    )
    if match and not _SECOND_REQUEST.search(command):
        return execute_action("search_page", {"text": match.group(1) or match.group(2)})

    match = re.fullmatch(r"type(?: in)? (.+)", command, re.IGNORECASE)
    if match and not _SECOND_REQUEST.search(command) \
            and not re.search(r"\b(?:press|hit|enter)\b", lowered):
        return execute_action(
            "type_here" if dictation.another_app_in_front() else "type_in_page",
            {"text": match.group(1)})

    return None


def _level_command(lowered):
    """Volume and brightness: 'volume 50', 'turn it up a bit', 'dim the screen'."""

    words = _digits(lowered)
    bright = bool(re.search(r"\bbright|\bdim|\bdarker", words))
    if not bright and re.fullmatch(r"(?:un)?mute(?: (?:it|(?:the |my )?(?:volume|sound|laptop)))?", words):
        return execute_action("change_volume", {
            "direction": "unmute" if words.startswith("un") else "mute"})

    thing = r"(?:the |my )?(?:screen |laptop |system )?(?:volume|sound|brightness)"
    number = r"(\d{1,3}) ?(?:%|percent)?"

    match = re.fullmatch(
        rf"(?:(?:set|change|make|put|turn|increase|decrease|reduce|raise|lower|bring)"
        rf"(?: up| down)? )?{thing}(?: (?:up|down))?(?: (?:to|at))? {number}", words
    )
    if match and not re.search(r"\bby\b", words):
        # "volume up 20" is a change, "volume 20" and "increase it to 20" aren't.
        if not re.search(r"\b(?:up|down) \d", words):
            level = int(match.group(1))
            if level > 100:
                return None
            if bright:
                return execute_action("change_brightness", {"level": level})
            return execute_action("change_volume", {"direction": "set", "percent": level})

    match = re.fullmatch(rf"(full|max|maximum|highest|minimum|lowest) {thing}"
                         rf"|{thing} (?:to |at )?(?:the )?(full|max|maximum|highest|minimum|lowest)", words)
    if match:
        level = 0 if (match.group(1) or match.group(2)) in ("minimum", "lowest") else 100
        if bright:
            return execute_action("change_brightness", {"level": level})
        return execute_action("change_volume", {"direction": "set", "percent": level})

    up = r"(?:increase|raise|turn up|louder|brighter|brighten)"
    down = r"(?:decrease|reduce|lower|turn down|quieter|softer|dimmer|darker|dim)"
    match = re.fullmatch(
        rf"(?:(?:{up}|(?P<d1>{down}))(?: {thing}| it| the screen)?"
        rf"|(?:turn )?(?:{thing}|it) (?:up|(?P<d2>down))"
        rf"|(?:make|turn) (?:it|the screen) (?:up|louder|brighter|(?P<d3>down|quieter|softer|dimmer|darker)))"
        rf"(?: (?P<little>a (?:little )?bit|a little|slightly)| (?P<lot>a lot|more))?"
        rf"(?: (?:by )?{number})?", words
    )
    if match:
        amount = int(match.groups()[-1] or (4 if match.group("little") else
                                            30 if match.group("lot") else 10))
        lower = bool(match.group("d1") or match.group("d2") or match.group("d3"))
        if bright:
            amount = max(amount, 10)
            return execute_action("change_brightness", {"change": -amount if lower else amount})
        return execute_action("change_volume", {
            "direction": "down" if lower else "up", "percent": amount})
    return None


_MACHINE = r"(?:the |my |this )?(?:laptop|computer|pc|system|screen|windows)"
_LAPTOP_PHRASES = (
    (r"(?:cancel|stop|abort)(?: the)? (?:shut ?down|restart)", "laptop_power", {"action": "cancel"}),
    (rf"lock(?: {_MACHINE}| it)", "laptop_power", {"action": "lock"}),
    (rf"(?:shut ?down|turn off|power off|switch off|shut off) (?!.*screen){_MACHINE}"
     rf"|shut {_MACHINE} down|turn {_MACHINE} off", "laptop_power", {"action": "shut down"}),
    (rf"(?:restart|reboot) {_MACHINE}", "laptop_power", {"action": "restart"}),
    (rf"(?:put {_MACHINE} to|{_MACHINE}) sleep", "laptop_power", {"action": "sleep"}),
    (r"minimi[sz]e(?: (?:it|this|(?:the |this )?window))?", "move_window", {"how": "minimise"}),
    (r"maximi[sz]e(?: (?:it|this|(?:the |this )?window))?", "move_window", {"how": "maximise"}),
    (r"(?:show|go to)(?: me)?(?: the| my)? desktop|minimi[sz]e (?:everything|all(?: (?:the )?windows)?)",
     "move_window", {"how": "desktop"}),
    (r"what(?:'s|\u2019s|s| is)? (?:the )?time(?: is it)?(?: now)?|tell me the time|time",
     "tell_time", {}),
    (r"what(?:'s|\u2019s|s| is)? (?:the |today'?s )?(?:date|day)(?: is it)?(?: today)?"
     r"|what(?:'s|\u2019s| is) today", "tell_time", {"what": "date"}),
    (r"(?:(?:what(?:'s|\u2019s|s| is)|how(?:'s|\u2019s| is)|check|show me|tell me) )?(?:the |my )?(?:laptop )?"
     r"battery(?: (?:level|percentage|percent|status|life|left))?"
     r"|how much battery (?:do i have|is|have i got)(?: left)?", "battery_level", {}),
    (r"what can you do(?: for me)?|help(?: me)?|what are your (?:features|commands)",
     "list_abilities", {}),
)


def _laptop_command(lowered):
    for pattern, action, arguments in _LAPTOP_PHRASES:
        if re.fullmatch(pattern, lowered):
            return execute_action(action, arguments)
    return None


_HAND_WORDS = r"(?:hand|gesture|camera|webcam|\bcam\b)"
_OFF_WORDS = r"\b(?:off|turn of|stop|close|disable|end|exit|quit|kill|shut)\b"


def _hand_command(lowered):
    """Turn hand control on or off."""

    if len(lowered.split()) > 9 or _SECOND_REQUEST.search(lowered):
        return None

    match = re.fullmatch(
        r"(?:(?:okay|ok|so|hey) )?"
        r"(?:(turn on|switch on|start|enable|turn off|turn of|switch off|stop|close|disable) )?"
        r"(?:the |my )?(?:(?:finger|hand|air|virtual) (?:mouse|pointer|cursor)|mouse)"
        r"(?: (?:mode|control))?(?: (on|off))?(?: now)?", lowered
    )
    if match and lowered not in ("mouse", "the mouse", "my mouse"):
        choice = match.group(2) or match.group(1)
        return execute_action("finger_mouse", {
            "on": choice in ("on", "turn on", "switch on", "start", "enable")
            if choice else None})

    # The camera must be easy to turn off, so while it is on, anything that
    # sounds like it will do. "Hand" is often heard as "and" or "hang".
    if hands.is_on() and re.search(_OFF_WORDS, lowered) and (
        re.search(_HAND_WORDS, lowered)
        or re.fullmatch(r"(?:\w+ )?turn (?:off|of) (?:the )?\w+ controls?", lowered)
    ):
        return execute_action("hand_control", {"on": False})

    match = re.fullmatch(
        r"(?:(?:okay|ok|so|hey) )?"
        r"(?:(turn on|switch on|start|enable|open|turn off|turn of|switch off|stop|close|disable) )?"
        r"(?:the |my )?(?:hands?|gestures?|hand gestures?)"
        r" ?(?:controls?|tracking|gestures?|mode)(?: (on|off))?(?: (?:now|again))?", lowered
    )
    if match:
        choice = match.group(2) or match.group(1)
        return execute_action("hand_control", {
            "on": choice in ("on", "turn on", "switch on", "start", "enable", "open")
            if choice else None})
    if re.fullmatch(r"(?:turn off|switch off|stop|close) (?:the |my )?(?:web)?cam(?:era)?", lowered):
        return execute_action("hand_control", {"on": False})
    return None


def handle_command(text):
    command = clean_phrase(text)
    lowered = command.lower()

    match = WEATHER.fullmatch(lowered)
    if match:
        return execute_action("get_weather", {"place": match.group(1) or ""})

    if re.fullmatch(
        r"(?:(?:take|capture|grab|get|click)\s+)?(?:(?:a|an|the|my)\s+)?"
        r"(?:screen\s*shot|s\.?\s?s\.?)(?:\s+of\s+(?:my|the)\s+screen)?"
        r"|capture\s+(?:my|the)\s+screen",
        lowered
    ):
        return execute_action("take_screenshot")

    if LOOK.fullmatch(lowered):
        return execute_action("look_at_screen")

    result = _laptop_command(lowered) or _level_command(lowered)
    if result:
        return result

    result = _hand_command(lowered)
    if result:
        return result

    result = _browser_command(command, lowered)
    if result:
        return result

    match = re.fullmatch(
        r"remember\s+(?:that\s+(.+)|((?:my|i|i'm|i\u2019m|i've|i\u2019ve|we)\s+.+))",
        command, re.IGNORECASE
    )
    if match:
        return execute_action("remember_fact", {"fact": match.group(1) or match.group(2)})
    if re.fullmatch(
        r"what (?:do|have) you (?:remember|saved?|know)(?: about me)?", lowered
    ):
        return execute_action("list_memories")
    if re.fullmatch(r"forget everything(?: (?:about me|you know(?: about me)?))?", lowered):
        return execute_action("forget_fact", {"about": "everything"})

    result = _reminder_command(command)
    if result:
        return result

    match = re.fullmatch(
        r"(?:cancel|stop|delete)\s+(?:the\s+|my\s+)?(all\s+)?(?:the\s+|my\s+)?"
        r"(?:timer|reminder|alarm)s?", lowered
    )
    if match:
        return execute_action("cancel_reminder", {"which": "all" if match.group(1) else ""})

    match = re.fullmatch(
        r"(?:(?:start|activate|turn on|switch to|enter)\s+)?(?:the\s+|my\s+)?(.+?)\s+mode(?:\s+on)?",
        lowered
    )
    if match and match.group(1) in SETTINGS["modes"]:
        return execute_action("start_mode", {"name": match.group(1)})

    match = re.fullmatch(
        r"(?:open\s+spotify\s+and\s+)?play\s+(.+?)\s+(?:on|in|from)\s+spotify"
        r"|open\s+spotify\s+and\s+play\s+(.+)", command, re.IGNORECASE
    )
    if match:
        query = match.group(1) or match.group(2)
        vague = re.fullmatch(
            r"(?:(?:a|some|any|the|my)\s+)?(?:music|songs?|something|it|this|that)",
            query, re.IGNORECASE
        )
        # The model can ask which song, or choose one.
        if vague or _SECOND_REQUEST.search(query):
            return None
        return execute_action("play_spotify", {"query": query})

    match = re.fullmatch(r"play\s+(.+?)\s+(?:on|from)\s+you\s?tube", command, re.IGNORECASE)
    if match and not _SECOND_REQUEST.search(match.group(1)):
        return execute_action("play_youtube", {"query": match.group(1)})

    match = re.fullmatch(
        r"open\s+(?:up\s+)?(?:the\s+|my\s+)?(?:project\s+(.+)|(.+?)\s+project)",
        command, re.IGNORECASE
    )
    if match and not _SECOND_REQUEST.search(command):
        return execute_action("open_project", {"name": match.group(1) or match.group(2)})

    match = re.fullmatch(
        r"(?:open up|open|launch|start|run)\s+(?:the\s+|my\s+)?(.+)", lowered
    )
    if match:
        target = match.group(1)
        another = re.fullmatch(
            r"(?:(?:a|an)\s+)?(?:new|another)\s+(.+?)(?:\s+window)?"
            r"|(.+?)\s+(?:in\s+)?(?:a\s+)?new\s+window", target
        )
        if another:
            app = another.group(1) or another.group(2)
            if _app_name(app) in APPLICATIONS or apps.find(app, sure=True):
                return execute_action("open_application", {"name": app, "new_window": True})
            return None
        site = re.sub(r"^website\s+", "", target)
        target = re.sub(r"\s+(?:app|folder|website)$", "", target)
        if _app_name(target) in APPLICATIONS:
            return execute_action("open_application", {"name": target})
        if target in FOLDERS:
            return execute_action("open_folder", {"name": target})
        for candidate in (target, site):
            if resolve_website(candidate):
                return execute_action("open_website", {"site": candidate})
        if len(target.split()) <= 4 and not _SECOND_REQUEST.search(target) \
                and apps.find(target, sure=True):
            return execute_action("open_application", {"name": target})
        return None

    match = re.fullmatch(r"(?:close|quit|exit)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?", lowered)
    if match:
        name = _app_name(re.sub(
            r"^(?:all\s+)?(?:the\s+|my\s+)?|\s+(?:windows?|completely)$", "", match.group(1)))
        if _SECOND_REQUEST.search(lowered) or len(name.split()) > 4:
            return None
        if name in PROGRAMS or open_windows.is_terminal(name) or _windows_of(name) \
                or apps.find(name, sure=True):
            return execute_action("close_application", {"name": name})
        return None

    match = re.fullmatch(
        r"search\s+(?:on\s+)?you\s?tube\s+for\s+(.+)"
        r"|search\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+you\s?tube", command, re.IGNORECASE
    )
    if match and not _SECOND_REQUEST.search(command):
        return execute_action("search_youtube", {"query": match.group(1) or match.group(2)})

    match = re.fullmatch(
        r"(?:(?:search|google)\s+(?:for|about|on)|search|google)\s+(.+)",
        command, re.IGNORECASE
    )
    if match:
        query = match.group(1)
        if _NOT_A_QUERY.match(query) or _SECOND_REQUEST.search(query):
            return None
        return execute_action("web_search", {"query": query})

    if re.fullmatch(r"(?:stop|pause) (?:the |this )?(?:music|song|video|playing)", lowered):
        return execute_action("control_media", {"action": "play_pause"})
    if re.fullmatch(r"(?:play|pause|resume)(?:\s+(?:the\s+)?(?:music|song|video))?", lowered):
        return execute_action("control_media", {"action": "play_pause"})
    if re.fullmatch(r"(?:next|skip)(?:\s+(?:this\s+|the\s+)?(?:song|track))?", lowered):
        return execute_action("control_media", {"action": "next"})
    if re.fullmatch(r"previous\s+(?:song|track)", lowered):
        return execute_action("control_media", {"action": "previous"})

    return None
