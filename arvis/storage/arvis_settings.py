"""Personal settings, read from arvis_settings.json if that file exists.

Copy arvis_settings.example.json to arvis_settings.json and edit it.
Restart ARVIS after changing it.
"""

import json
import os

from arvis.paths import ROOT

SETTINGS_FILE = os.path.join(ROOT, "arvis_settings.json")

DEFAULTS = {
    # ARVIS's voice, and how fast it talks: 0 is normal, -10 is 10% slower.
    "voice": "en-US-JennyNeural",
    "voice_speed": 5,
    # "local" hears "Hey Jarvis" on this laptop. "cloud" is the old way, which
    # sends everything the microphone picks up to Groq.
    "wake_word": "local",
    # Lower (e.g. 0.1) wakes more easily, higher (e.g. 0.6) has fewer false alarms.
    "wake_threshold": 0.2,
    # "local" turns speech into text on this laptop. "cloud" uses Groq, which
    # needs less memory but has a daily limit on the free plan.
    "speech": "local",
    # Where to keep the 660 MB speech model, e.g. "D:/arvis_models". Empty means
    # inside the ARVIS folder. Use forward slashes in the path.
    "speech_model_folder": "",
    # More ways to wake ARVIS, and what it answers. They need "speech": "local".
    "wake_phrases": {
        "wakey wakey": "I'm up, I'm up. What do you need?",
        "daddy's home": "Welcome home. What are we doing?",
        "i need you": "I'm here. What do you need?"
    },
    # Only reply to your voice. Say "learn my voice" first. A higher strictness
    # (up to 10) lets fewer other people through but may ignore you more often.
    "voice_lock": False,
    "voice_strictness": 0,
    # Hear quiet voices and whispers. Turn it off if ARVIS reacts to a quiet TV or
    # to people talking further away.
    "hear_whispers": True,
    # Go back to waiting for "Hey Jarvis" after this many quiet minutes. 0 = never.
    "auto_sleep_minutes": 5,
    # Your city, for "what's the weather?".
    "city": "",
    # The Gemini model used when Groq's free limit is used up. It needs a
    # GEMINI_API_KEY in .env. Empty picks the newest Flash-Lite.
    "backup_model": "",
    # Keep listening, with an icon near the clock, when the window is closed.
    "stay_in_tray": False,
    # Opens ARVIS and wakes it from any app. Empty turns it off.
    "hotkey": "ctrl+alt+j",
    # Let ARVIS click, type and scroll in your browser when you ask.
    "browser_control": True,
    # Which camera hand control uses (0 is the first), and after how many
    # minutes without a hand the camera turns itself off. 0 = never.
    "camera": 0,
    "hand_control_minutes": 3,
    # The Groq model that looks at the screen.
    "vision_model": "qwen/qwen3.8-27b",
    # Extra folders to look for projects in.
    "project_folders": [],
    # Nicknames for projects, e.g. {"portfolio": "D:/code/my-site"}.
    "projects": {},
    "modes": {
        "study": {
            "apps": ["vs code"],
            "websites": ["leetcode"],
            "volume_down": 20,
            "minutes": 45,
            "message": "Your study session is over. Take a break."
        }
    }
}


def load_settings(path=SETTINGS_FILE):

    settings = json.loads(json.dumps(DEFAULTS))

    try:
        # utf-8-sig: Notepad may add an invisible mark at the start.
        with open(path, encoding="utf-8-sig") as file:
            personal = json.load(file)
    except FileNotFoundError:
        return settings
    except (OSError, ValueError) as error:
        print(f"\n[SETTINGS] {os.path.basename(path)} was ignored: {error}")
        return settings

    for name, default in DEFAULTS.items():
        value = personal.get(name, default) if isinstance(personal, dict) else default
        numbers = (int, float)
        if type(value) is type(default) or (
            type(value) in numbers and type(default) in numbers
        ):
            settings[name] = value
        else:
            print(f"\n[SETTINGS] '{name}' was ignored: wrong kind of value.")

    settings["wake_phrases"] = {
        phrase: reply for phrase, reply in settings["wake_phrases"].items()
        if phrase.strip() and isinstance(reply, str) and reply.strip()
    }
    settings["modes"] = {
        str(name).lower(): mode
        for name, mode in settings["modes"].items() if isinstance(mode, dict)
    }
    return settings


def save_settings(changes, path=SETTINGS_FILE):
    """Update some settings in the user's file, leaving the rest as it is."""

    try:
        with open(path, encoding="utf-8-sig") as file:
            personal = json.load(file)
    except FileNotFoundError:
        personal = {}
    except ValueError:
        # Saving now would wipe what the user wrote by hand.
        raise ValueError("arvis_settings.json has a typing mistake in it. Fix that first.")

    if not isinstance(personal, dict):
        raise ValueError("arvis_settings.json should start with { and end with }.")

    personal.update(changes)
    with open(path + ".tmp", "w", encoding="utf-8") as file:
        json.dump(personal, file, indent=2, ensure_ascii=False)
    os.replace(path + ".tmp", path)
