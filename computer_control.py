
import os
import re
import shutil
import subprocess
import webbrowser
from urllib.parse import quote_plus


# ==================================================
# APPLICATION PATHS
# ==================================================

def find_chrome():

    paths = [
        os.path.expandvars(
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"
        ),
        os.path.expandvars(
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
        ),
        os.path.expandvars(
            r"%LocalAppData%\Google\Chrome\Application\chrome.exe"
        )
    ]

    found = shutil.which("chrome")

    if found:
        return found

    for path in paths:
        if os.path.isfile(path):
            return path

    return None


def find_vscode():

    paths = [
        os.path.expandvars(
            r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"
        ),
        os.path.expandvars(
            r"%ProgramFiles%\Microsoft VS Code\Code.exe"
        ),
        os.path.expandvars(
            r"%ProgramFiles(x86)%\Microsoft VS Code\Code.exe"
        )
    ]

    for path in paths:
        if os.path.isfile(path):
            return path

    found = shutil.which("code")

    if found:
        return found

    return None


# ==================================================
# APPLICATION LAUNCHER
# ==================================================

def open_application(name):

    name = name.lower().strip()

    applications = {
        "notepad": ["notepad.exe"],
        "calculator": ["calc.exe"],
        "paint": ["mspaint.exe"],
        "file explorer": ["explorer.exe"],
        "explorer": ["explorer.exe"],
        "command prompt": ["cmd.exe"],
        "powershell": ["powershell.exe"],
        "task manager": ["taskmgr.exe"],
    }

    if name in ("chrome", "google chrome"):

        path = find_chrome()

        if not path:
            return False

        subprocess.Popen([path])
        return True

    if name in ("vs code", "visual studio code", "vscode"):

        path = find_vscode()

        if not path:
            return False

        if path.lower().endswith((".cmd", ".bat")):
            subprocess.Popen(["cmd", "/c", path])
        else:
            subprocess.Popen([path])

        return True

    if name in applications:

        subprocess.Popen(applications[name])
        return True

    return False


# ==================================================
# GOOGLE SEARCH
# ==================================================

def google_search(query):

    query = query.strip()

    if not query:
        return "What would you like me to search for?"

    url = (
        "https://www.google.com/search?q="
        + quote_plus(query)
    )

    try:

        chrome = find_chrome()

        if chrome:
            subprocess.Popen([chrome, "--new-tab", url])
            return f"Opened a new Chrome tab and searched for {query}."

        opened = webbrowser.open(url, new=2)

        if opened:
            return f"Opened a new browser tab and searched for {query}."

        return "I couldn't open a browser for that search."

    except Exception as error:

        return f"The search failed: {error}"


# ==================================================
# COMMAND HANDLER
# ==================================================

def handle_command(command):

    command = command.lower().strip()

    # Remove punctuation at the end
    command = re.sub(r"[.!?,]+$", "", command).strip()

    # Remove common polite prefixes
    command = re.sub(
        r"^(please\s+|can you\s+|could you\s+|would you\s+|"
        r"jarvis\s+|hey jarvis\s+)",
        "",
        command
    ).strip()

    # ----------------------------------------------
    # APPLICATION COMMANDS
    # ----------------------------------------------

    app_aliases = {
        "vs code": "vs code",
        "visual studio code": "visual studio code",
        "vscode": "vscode",
        "chrome": "chrome",
        "google chrome": "google chrome",
        "calculator": "calculator",
        "notepad": "notepad",
        "paint": "paint",
        "file explorer": "file explorer",
        "explorer": "explorer",
        "command prompt": "command prompt",
        "powershell": "powershell",
        "task manager": "task manager"
    }

    for phrase, app in app_aliases.items():

        if command in (
            f"open {phrase}",
            f"launch {phrase}",
            f"start {phrase}",
            f"run {phrase}",
            f"open up {phrase}",
            f"get {phrase} up"
        ):

            try:

                if open_application(app):
                    return f"Successfully opened {app}."

                return f"I couldn't locate {app} on your laptop."

            except Exception as error:

                return f"Failed to open {app}: {error}"

    # ----------------------------------------------
    # SEARCH COMMANDS
    # ----------------------------------------------

    search_prefixes = [
        "search for ",
        "search about ",
        "search ",
        "google ",
        "look up ",
        "find information about ",
        "find information on ",
        "can you search for ",
        "can you search about ",
        "can you look up ",
        "could you search for ",
        "could you search about ",
        "please search for ",
        "please search about "
        "also search about ",
        "also search for ",
    ]

    for prefix in search_prefixes:

        if command.startswith(prefix):

            query = command[len(prefix):].strip()

            if query:
                return google_search(query)

    # ----------------------------------------------
    # WEBSITE COMMANDS
    # ----------------------------------------------

    if command.startswith("open website "):

        website = command[len("open website "):].strip()

        if website:

            if not website.startswith(("https://", "http://")):
                website = "https://" + website

            try:

                chrome = find_chrome()

                if chrome:
                    subprocess.Popen([chrome, "--new-tab", website])
                    return f"Opened {website} in Chrome."

                if webbrowser.open(website, new=2):
                    return f"Opened {website} in a new browser tab."

                return "I couldn't open that website."

            except Exception as error:

                return f"Website opening failed: {error}"

    # ----------------------------------------------
    # FOLDER COMMANDS
    # ----------------------------------------------

    folders = {
        "downloads": os.path.join(
            os.path.expanduser("~"), "Downloads"
        ),
        "desktop": os.path.join(
            os.path.expanduser("~"), "Desktop"
        ),
        "documents": os.path.join(
            os.path.expanduser("~"), "Documents"
        )
    }

    for name, path in folders.items():

        if command in (
            f"open {name}",
            f"open my {name}",
            f"open up {name}"
        ):

            try:

                if os.path.isdir(path):
                    os.startfile(path)
                    return f"Opening {name}."

                return f"I couldn't find your {name} folder."

            except Exception as error:

                return f"Folder opening failed: {error}"

    # ----------------------------------------------
    # NO MATCH
    # ----------------------------------------------

    return None
