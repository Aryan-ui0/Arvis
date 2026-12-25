"""Finds the apps installed on this laptop, the way the Start menu does.

Only things that are in the Start menu can be opened.
"""

import difflib
import json
import os
import re
import subprocess
import time

FOLDERS = (
    r"%AppData%\Microsoft\Windows\Start Menu\Programs",
    r"%ProgramData%\Microsoft\Windows\Start Menu\Programs",
)
# Shortcuts that come along with an app but aren't the app.
_NOT_APPS = re.compile(
    r"\b(?:uninstall\w*|remove|readme|read me|help|documentation|docs|manuals?|license|"
    r"release notes|website|web site|homepage|setup|repair|faq|support|recovery)\b",
    re.IGNORECASE
)
REFRESH_SECONDS = 600

_found = {}
_found_at = 0.0


def _shortcuts():
    found = {}
    for folder in FOLDERS:
        for place, _, files in os.walk(os.path.expandvars(folder)):
            for file in files:
                name, kind = os.path.splitext(file)
                if kind.lower() in (".lnk", ".appref-ms") and not _NOT_APPS.search(name):
                    found.setdefault(name, os.path.join(place, file))
    return found


def _store_apps():
    """Apps from the Microsoft Store have no shortcut file, so ask Windows."""
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
         "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
        capture_output=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    listed = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    return {
        item["Name"]: "shell:AppsFolder\\" + item["AppID"]
        for item in (listed if isinstance(listed, list) else [listed])
        # Websites and documents can be in the Start menu too.
        if item["Name"] and "://" not in item["AppID"] and not _NOT_APPS.search(item["Name"])
    }


def installed():
    """Every app in the Start menu: its name, and what opens it."""
    global _found, _found_at
    if not _found or time.monotonic() - _found_at > REFRESH_SECONDS:
        found = {}
        for source in (_store_apps, _shortcuts):
            try:
                found.update(source())
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                print(f"\n[APPS] {error!r}")
        _found, _found_at = found, time.monotonic()
    return _found


def _plain(name):
    return " ".join(re.findall(r"\w+", name.lower()))


def find(name, sure=False):
    """Return (its real name, what opens it), or None.

    With sure, a similar name isn't enough.
    """
    wanted = _plain(re.sub(r"\s+app$", "", str(name).strip(), flags=re.IGNORECASE))
    if len(wanted) < 2:
        return None
    apps = {}
    for real in installed():
        apps.setdefault(_plain(real), real)

    joined = wanted.replace(" ", "")
    matches = [app for app in apps if app.replace(" ", "") == joined]
    if not matches and len(wanted) > 2:
        matches = [app for app in apps if f" {wanted} " in f" {app} "]
    if not matches and not sure:
        matches = difflib.get_close_matches(wanted, apps, n=1, cutoff=0.8)
    if not matches:
        return None
    real = apps[min(matches, key=len)]
    return real, installed()[real]


def start(target):
    if target.startswith("shell:"):
        subprocess.Popen(["explorer.exe", target])
    else:
        os.startfile(target)
