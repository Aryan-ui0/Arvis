"""Everything ARVIS is allowed to do to the laptop.

Only the actions listed here can run. The language model picks an action by
name, and execute_action() checks its arguments before anything happens.
"""

import ctypes
import os
import re
import shutil
import subprocess
import webbrowser
from dataclasses import dataclass
from urllib.parse import quote_plus, urlsplit

try:
    import psutil
except ImportError:
    psutil = None


@dataclass
class ActionResult:
    ok: bool
    message: str
    needs_confirmation: bool = False
    # Set when confirmation is needed: the (name, arguments) to run after a yes.
    action: tuple | None = None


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
    return _first_file([
        r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
        r"%ProgramFiles%\Microsoft VS Code\Code.exe",
        r"%ProgramFiles(x86)%\Microsoft VS Code\Code.exe",
    ]) or shutil.which("code")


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
    if name not in FOLDERS:
        return ActionResult(False, f"I don't have a shortcut to {name}.")
    subprocess.Popen(["explorer.exe", FOLDERS[name]])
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
]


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


def handle_command(text):
    command = clean_phrase(text)
    lowered = command.lower()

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
