"""Types what the user says into the app they are using.

Only the user can start this. Words go to the app that was in front when the
first ones were typed. If another app comes to the front, they wait.
"""

import re
import time

from arvis.control import browser
from arvis.control import windows_input as win
from arvis.control.open_windows import TERMINALS

BACKSPACE = 0x08
PIECE = 40              # characters sent at once, so a slow app keeps up
LONGEST_WAIT = 2000     # characters kept while the right app isn't in front

_VERB = r"(?:type|write|typing|writing|dictate|dictating|dictation)"
START = re.compile(
    r"(?:(?:start|begin|turn on|enable|take)\s+(?:a\s+|voice\s+|the\s+)?"
    r"(?:typing|writing|dictation|dictating)(?:\s+mode)?(?:\s+(?:what|everything)\s+i\s+(?:say|speak))?"
    r"|(?:write|type|take|note)\s+(?:this|that|it)\s+down|(?:write|type)\s+(?:this|for\s+me|with\s+my\s+voice)"
    r"|(?:type|write)(?:\s+down)?\s+(?:what|whatever|everything|as)\s+i(?:'m|\u2019m|\s+am)?\s+"
    r"(?:say|speak|talk|saying|speaking|talking)"
    r"|type|voice\s+typing|dictate|dictation(?:\s+mode)?|let\s+me\s+dictate|i\s+want\s+to\s+dictate)"
    r"(?:\s+(?:in|into|on)\s+(?P<app>[^,.:;!?]{2,40})|\s+here)?",
    re.IGNORECASE
)
# "Write this down: buy milk." Without the pause it could be another request.
START_WITH_WORDS = re.compile(
    r"\W*(?:please\s+)?(?:(?:write|type)\s+this(?:\s+down)?|take\s+this\s+down)\s*[,:.\-]+\s*(?P<words>\S.*)",
    re.IGNORECASE | re.DOTALL
)

_STOP_WORDS = (r"(?:stop|end|finish|quit)\s+(?:the\s+|voice\s+)?(?:typing|writing|dictation|dictating)"
               r"(?:\s+mode)?|stop\s+dictate")
STOP = re.compile(
    rf"(?:(?:hey\s+)?(?:jarvis|arvis)\s+)?(?:{_STOP_WORDS}|stop|"
    r"(?:i'm\s+|i\s+am\s+)?(?:done|finished)\s+(?:typing|writing|dictating)|turn\s+off\s+dictation)"
    r"(?:\s+(?:now|please))?(?:\s+(?:jarvis|arvis))?"
)
_STOP_AT_END = re.compile(
    rf"(?:^|[.!?,]\s+)(?:okay\s+|ok\s+)?(?:{_STOP_WORDS})\W*$", re.IGNORECASE)
UNDO = re.compile(r"(?:scratch|delete|undo|remove|erase)\s+(?:that|this|it|the\s+last\s+(?:part|bit|sentence|one))"
                  r"|no\s+scratch\s+that")
ENTER = re.compile(r"(?:press|hit)\s+(?:the\s+)?enter|send\s+(?:it|the\s+message)")
HERE = re.compile(r"(?:type|write)(?:\s+it)?\s+(?:in\s+)?here(?:\s+instead)?")

_NEW = re.compile(r"\s*\b(?:new|next)\s+(line|paragraph)\b[.,!?;:]*\s*", re.IGNORECASE)
_BEFORE = {"a", "an", "the", "this", "that", "our", "your", "my", "their", "his", "her", "its",
           "brand", "whole", "another", "each", "every", "every", "in", "completely"}
_AFTER = {"of", "is", "was", "for", "in", "that", "which", "has", "will"}
_MARKS = {"question mark": "?", "exclamation mark": "!", "exclamation point": "!", "full stop": "."}
_MARK = re.compile(rf"[\s,.!?]*\b({'|'.join(_MARKS)})\W*$", re.IGNORECASE)


class Wait(Exception):
    """The words can't be typed here yet. Says why."""


def _plain(text):
    text = re.sub(r"[^\w\s']", " ", text.lower().replace("\u2019", "'"))
    return " ".join(text.split())


def _split_lines(text):
    """Cut "Dear sir new line I am ill" into words and new lines."""

    parts, start = [], 0

    for match in _NEW.finditer(text):
        before = re.findall(r"[\w']+$", text[:match.start()].rstrip())
        after = re.match(r"[\w']+", text[match.end():])
        # "A new line of phones" is about something else.
        if (before and before[0].lower() in _BEFORE) or (after and after[0].lower() in _AFTER):
            continue
        parts += [("words", text[start:match.start()]), (match.group(1).lower(), "")]
        start = match.end()

    parts.append(("words", text[start:]))
    return [part for part in parts if part[0] != "words" or part[1].strip()]


def understand(text):
    """Turn one spoken sentence into a list of things to do."""

    plain = _plain(text)

    for pattern, name in ((STOP, "stop"), (UNDO, "undo"), (ENTER, "enter"), (HERE, "here")):
        if pattern.fullmatch(plain):
            return [(name, "")]

    ending = _STOP_AT_END.search(text)
    if ending:
        # Keep the full stop, but not a comma.
        text = (text[:ending.start()] + text[ending.start():ending.start() + 1]).rstrip(" ,")

    parts = _split_lines(text)
    if parts and parts[-1][0] == "words":
        words = parts[-1][1]
        mark = _MARK.search(words)
        if mark and mark.start():
            parts[-1] = ("words", words[:mark.start()] + _MARKS[mark.group(1).lower()])

    return parts + ([("stop", "")] if ending else [])


class Dictation:

    def __init__(self):
        self.program = None     # where it types, once the first words are there
        self.waiting = []       # what couldn't be typed yet
        self.typed = []         # the length of each piece, for "scratch that"
        self.line_start = True

    def _check_place(self):

        if win.own_window_in_front():
            raise Wait("Click where I should type")
        window = win.front_window()
        program = win.program(window) if window else ""
        if not program:
            raise Wait("Click where I should type")
        if program in TERMINALS:
            raise Wait("I don't type into terminals. Click somewhere else")
        if self.program and program != self.program:
            raise Wait("Another app is in front. Go back, or say \"type here\"")

        place = browser.typing_place(program)
        if place == "password":
            raise Wait("That's a password box, so I won't type there")
        if place == "no":
            raise Wait("Click the text box I should type in")
        return program

    def _type(self, text, program):
        """Returns how much was typed before another app got in the way."""
        for start in range(0, len(text), PIECE):
            try:
                win.type_text({program}, text[start:start + PIECE])
            except win.NotInFront:
                return start
            if start + PIECE < len(text):
                time.sleep(0.02)
        return len(text)

    def _write(self, words, program, exactly=False):

        if not exactly:
            words = win.clean_text(words, 5000)
            if self.line_start:
                words = words[:1].upper() + words[1:]
            elif words[:1] not in ".,!?;:":
                words = " " + words

        done = self._type(words, program)
        if done:
            self.typed.append(done)
            self.line_start = False
        return words[done:]

    def _do(self, part):
        """Do one thing. Returns what is left of it, if anything."""

        name, words = part
        program = self._check_place()

        try:
            if name in ("words", "exactly"):
                rest = self._write(words, program, name == "exactly")
                self.program = program
                if rest:
                    return "exactly", rest  # perhaps from the middle of a word
            elif name in ("line", "paragraph"):
                # Shift and Enter doesn't send a message in chat apps.
                times = 2 if name == "paragraph" else 1
                for _ in range(times):
                    win.press({program}, win.SHIFT, win.ENTER)
                self.program = program
                self.typed.append(times)
                self.line_start = True
            elif name == "undo" and self.typed:
                for _ in range(self.typed[-1]):
                    win.press({program}, BACKSPACE)
                self.typed.pop()
                self.line_start = not self.typed
            elif name == "enter":
                win.press({program}, win.ENTER)
                self.typed.clear()
                self.line_start = True
        except win.NotInFront:
            return part
        return None

    def carry_on(self):
        """Type what is waiting. Returns why it can't, or ""."""

        while self.waiting:
            try:
                rest = self._do(self.waiting[0])
            except Wait as reason:
                return str(reason)
            if rest:
                self.waiting[0] = rest
                return "Another app got in the way"
            self.waiting.pop(0)
        return ""

    def hear(self, text):
        """Deal with one sentence. Returns (whether to go on, what is wrong)."""

        go_on = True

        for name, words in understand(text):
            if name == "stop":
                go_on = False
            elif name == "here":
                self.program = None
                self.typed.clear()
                self.line_start = True
            elif name == "undo" and self.waiting:
                self.waiting.pop()
            # Enter is for what is on the screen now, so it never waits.
            elif name in ("undo", "enter") or len(self.unwritten()) < LONGEST_WAIT:
                self.waiting.append((name, words))

        problem = self.carry_on()
        if problem:
            self.waiting = [part for part in self.waiting if part[0] not in ("undo", "enter")]
        return go_on, problem

    def unwritten(self):
        """The words that are still waiting."""
        return " ".join(words for name, words in self.waiting
                        if name in ("words", "exactly"))


def type_once(text):
    """For "type hello". Raises Wait if it can't be typed here."""
    typing = Dictation()
    typing.waiting = [("exactly", win.clean_text(text))]
    problem = typing.carry_on()
    if problem:
        raise Wait(problem)


def another_app_in_front():
    """Whether the user is in an app other than a browser, ARVIS or a terminal."""
    try:
        if win.own_window_in_front():
            return False
        program = win.program(win.front_window())
    except (AttributeError, OSError):  # not on Windows
        return False
    return bool(program) and program not in browser.BROWSERS | TERMINALS | {"explorer.exe"}
