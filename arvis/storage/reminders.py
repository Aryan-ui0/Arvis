"""Timers and reminders. They are saved, so they survive a restart."""

import json
import os
import threading
import time
from datetime import datetime, timedelta

from arvis.paths import ROOT

MAX_MINUTES = 60 * 24 * 30
LATE_SECONDS = 120


def describe_duration(minutes):
    seconds = max(1, round(minutes * 60))
    parts = []
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute"), (1, "second")):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count} {name}{'' if count == 1 else 's'}")
    return " and ".join(parts[:2])


def describe_time(moment):
    when = datetime.fromtimestamp(moment)
    clock = when.strftime("%I:%M %p").lstrip("0")
    days = (when.date() - datetime.now().date()).days
    if days == 0:
        return f"at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    return f"on {when.strftime('%d %B')} at {clock}"


def next_time(clock):
    """The next time the clock shows HH:MM. Or an exact YYYY-MM-DD HH:MM."""
    clock = clock.strip().replace("T", " ")
    if " " in clock:
        return datetime.strptime(clock, "%Y-%m-%d %H:%M").timestamp()
    wanted = datetime.strptime(clock, "%H:%M")
    now = datetime.now()
    when = now.replace(hour=wanted.hour, minute=wanted.minute, second=0, microsecond=0)
    if when <= now:
        when += timedelta(days=1)
    return when.timestamp()


class Reminders:

    def __init__(self, path=None):
        self.path = path or os.path.join(ROOT, "arvis_data", "reminders.json")
        self.lock = threading.RLock()  # the window can remove items too
        self.items = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as file:
                return [
                    {"due": float(item["due"]), "message": str(item["message"])}
                    for item in json.load(file)
                ]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError, KeyError) as error:
            print("\n[REMINDERS] Couldn't read saved reminders:", error)
            # Keep the damaged file, so nothing is lost when a new one is saved.
            try:
                os.replace(self.path, self.path + ".damaged")
            except OSError:
                pass
            return []

    def _save(self):
        # Written to a second file first, so a crash can't leave half a file.
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "w", encoding="utf-8") as file:
            json.dump(self.items, file, indent=2)
        os.replace(self.path + ".tmp", self.path)

    def add(self, due, message):
        with self.lock:
            item = {"due": due, "message": message}
            self.items = sorted(self.items + [item], key=lambda item: item["due"])
            self._save()

    def remove(self, items):
        with self.lock:
            self.items = [item for item in self.items if item not in items]
            self._save()

    def take_due(self):
        """Remove and return the messages that should be announced now."""
        now = time.time()
        with self.lock:
            due = [item for item in self.items if item["due"] <= now]
            if not due:
                return []
            self.remove(due)
        return [
            f"This was due {describe_time(item['due'])}. {item['message']}"
            if now - item["due"] > LATE_SECONDS else item["message"]
            for item in due
        ]
