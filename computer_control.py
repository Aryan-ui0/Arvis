"""Everything ARVIS is allowed to do to the laptop.

Only the actions listed here can run. The language model picks an action by
name, and execute_action() checks its arguments before anything happens.
"""

import ctypes
import difflib
import os
import re
import shutil
import subprocess
import time
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote_plus, urlsplit

try:
    import psutil
except ImportError:
    psutil = None

import reminders as reminder_tools
from arvis_settings import load_settings

SETTINGS = load_settings()
REMINDERS = reminder_tools.Reminders()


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

# Terminals and File Explorer are left out on purpose: closing them could
# shut down ARVIS itself or the Windows desktop.
CLOSEABLE = {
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
}

WEBSITES = {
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
    chrome = find_chrome()
    if chrome:
        subprocess.Popen([chrome, "--new-tab", url])
        return True
    return webbrowser.open(url, new=2)


def _press_key(virtual_key, times=1):
    for _ in range(times):
        ctypes.windll.user32.keybd_event(virtual_key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(virtual_key, 0, 2, 0)


def _app_name(name):
    name = str(name).lower().strip()
    return APP_ALIASES.get(name, name)


def open_application(name):
    name = _app_name(name)

    if name not in APPLICATIONS:
        return ActionResult(False, f"I don't have {name} on my list of apps.")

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

    if name not in CLOSEABLE:
        return ActionResult(False, f"I'm not set up to close {name}.")

    if not confirmed:
        return ActionResult(
            False,
            f"That closes every {name} window. Say yes to confirm.",
            needs_confirmation=True
        )

    # No /F: the app is asked to close, so it can still offer to save work.
    done = subprocess.run(
        ["taskkill", "/IM", CLOSEABLE[name]],
        capture_output=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )

    if done.returncode == 0:
        return ActionResult(
            True, f"I've asked {name} to close. It may ask you to save first."
        )
    if done.returncode == 128:
        return ActionResult(False, f"{name} isn't running.")
    return ActionResult(False, f"Windows wouldn't let me close {name}.")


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


def web_search(query):
    query = str(query).strip()
    if not query:
        return ActionResult(False, "What would you like me to search for?")
    if _open_url("https://www.google.com/search?q=" + quote_plus(query)):
        return ActionResult(True, f"Searched Google for {query}.")
    return ActionResult(False, "I couldn't open a browser for that search.")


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
    if direction not in VOLUME_KEYS:
        return ActionResult(False, "I can turn the volume up or down, or mute it.")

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


def take_screenshot():
    from PIL import ImageGrab

    try:
        image = ImageGrab.grab(all_screens=True)
    except OSError:
        return ActionResult(False, "Windows wouldn't let me capture the screen.")

    folder = screenshots_folder()
    os.makedirs(folder, exist_ok=True)
    name = datetime.now().strftime("Screenshot %Y-%m-%d %H-%M-%S-%f")[:-3] + ".png"
    image.save(os.path.join(folder, name))
    return ActionResult(True, "Screenshot saved in your ARVIS Screenshots folder.")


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
    "open_folder": open_folder,
    "change_volume": change_volume,
    "control_media": control_media,
    "system_status": system_status,
    "take_screenshot": take_screenshot,
    "play_youtube": play_youtube,
    "open_project": open_project,
    "set_reminder": set_reminder,
    "list_reminders": list_reminders,
    "cancel_reminder": cancel_reminder,
    "start_mode": start_mode,
    "read_clipboard": read_clipboard,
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
    _tool("open_application", "Open an app on the user's laptop.",
          {"name": {"type": "string", "enum": list(APPLICATIONS)}}, ["name"]),
    _tool("close_application",
          "Close an app. The user is asked to confirm before it happens.",
          {"name": {"type": "string", "enum": list(CLOSEABLE)}}, ["name"]),
    _tool("open_website", "Open a website in the browser.",
          {"site": {"type": "string",
                    "description": "A domain or full address, e.g. youtube.com"}},
          ["site"]),
    _tool("web_search",
          "Show Google results in the user's browser. You cannot read them. "
          "Use only when the user asks to search or look something up.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("open_folder", "Open one of the user's folders.",
          {"name": {"type": "string", "enum": list(FOLDERS)}}, ["name"]),
    _tool("change_volume", "Turn the volume up or down, or toggle mute.",
          {"direction": {"type": "string", "enum": list(VOLUME_KEYS)},
           "percent": {"type": "integer",
                       "description": "How much to change it by, 2-100. Default 10."}},
          ["direction"]),
    _tool("control_media", "Play, pause or skip whatever is playing.",
          {"action": {"type": "string", "enum": list(MEDIA_KEYS)}}, ["action"]),
    _tool("system_status", "Get current CPU, memory and battery levels."),
    _tool("take_screenshot",
          "Save a screenshot when the user asks for one. You cannot see it."),
    _tool("play_youtube", "Find a song or video on YouTube and play it.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("open_project", "Open one of the user's coding projects in VS Code.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("set_reminder",
          "Set a timer or reminder. Give either minutes or at.",
          {"message": {"type": "string",
                       "description": "What to remind about. Leave out for a plain timer."},
           "minutes": {"type": "number", "description": "Minutes from now"},
           "at": {"type": "string", "description": "24-hour local time, HH:MM"}}),
    _tool("list_reminders", "List the timers and reminders that are set."),
    _tool("cancel_reminder", "Cancel a timer or reminder.",
          {"which": {"type": "string",
                     "description": "A word from the reminder, or 'all'"}}),
    _tool("read_clipboard",
          "Read the text the user has copied. Use only when they refer to "
          "something they copied, or say things like 'explain this' or 'fix "
          "this error' without saying what it is."),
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
    if confirmed and name == "close_application":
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


_UNITS = {"second": 1 / 60, "sec": 1 / 60, "minute": 1, "min": 1, "hour": 60, "hr": 60}
_LENGTH = r"(\d+(?:\.\d+)?)[\s-]*(second|sec|minute|min|hour|hr)s?"


def _reminder_command(command):
    """Understand simple timers such as 'remind me in 5 minutes to stretch'."""
    for pattern, order in (
        (rf"(?:set|start)\s+(?:a\s+)?timer\s+(?:for|of)\s+{_LENGTH}", (1, 2, None)),
        (rf"(?:set|start)\s+(?:a\s+)?{_LENGTH}\s+timer", (1, 2, None)),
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


def handle_command(text):
    command = clean_phrase(text)
    lowered = command.lower()

    if re.fullmatch(
        r"(?:(?:take|capture|grab|get|click)\s+)?(?:(?:a|an|the|my)\s+)?"
        r"(?:screen\s*shot|s\.?\s?s\.?)(?:\s+of\s+(?:my|the)\s+screen)?"
        r"|capture\s+(?:my|the)\s+screen",
        lowered
    ):
        return execute_action("take_screenshot")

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
        site = re.sub(r"^website\s+", "", target)
        target = re.sub(r"\s+(?:app|folder|website)$", "", target)
        if _app_name(target) in APPLICATIONS:
            return execute_action("open_application", {"name": target})
        if target in FOLDERS:
            return execute_action("open_folder", {"name": target})
        for candidate in (target, site):
            if resolve_website(candidate):
                return execute_action("open_website", {"site": candidate})
        return None

    match = re.fullmatch(r"(?:close|quit|exit)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?", lowered)
    if match:
        if _app_name(match.group(1)) in CLOSEABLE:
            return execute_action("close_application", {"name": match.group(1)})
        return None

    match = re.fullmatch(
        r"(?:(?:search|google|look up|find information)\s+(?:for|about|on)|"
        r"search|google|look up)\s+(.+)",
        command, re.IGNORECASE
    )
    if match:
        query = match.group(1)
        if _NOT_A_QUERY.match(query) or _SECOND_REQUEST.search(query):
            return None
        return execute_action("web_search", {"query": query})

    match = re.fullmatch(
        r"(?:turn\s+)?(?:the\s+)?volume\s+(up|down)|turn\s+(up|down)\s+the\s+volume|"
        r"(mute|unmute)(?:\s+(?:the\s+)?(?:volume|sound|laptop))?",
        lowered
    )
    if match:
        return execute_action(
            "change_volume", {"direction": next(g for g in match.groups() if g)}
        )

    if re.fullmatch(r"(?:play|pause|resume)(?:\s+(?:the\s+)?(?:music|song|video))?", lowered):
        return execute_action("control_media", {"action": "play_pause"})
    if re.fullmatch(r"(?:next|skip)(?:\s+(?:this\s+|the\s+)?(?:song|track))?", lowered):
        return execute_action("control_media", {"action": "next"})
    if re.fullmatch(r"previous\s+(?:song|track)", lowered):
        return execute_action("control_media", {"action": "previous"})

    return None
