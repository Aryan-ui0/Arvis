"""Tests for typing what the user says, with a pretend Windows.

Run with: python tests/test_dictation.py
"""

import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_assistant
from test_assistant import FakeGroq, voice
from arvis.control import computer_control as control
from arvis.control import dictation
from arvis.control import windows_input as win
from arvis.control.dictation import Dictation, START, START_WITH_WORDS, STOP, understand


class Screen:
    """One app with a text box."""

    def __init__(self, test, program="notepad.exe"):
        self.program, self.place, self.own, self.text = program, "box", False, ""
        self.steal_after = None
        for where, name, action in (
            (win, "own_window_in_front", lambda: self.own), (win, "front_window", lambda: 7),
            (win, "program", lambda window: self.program),
            (win, "type_text", self.type), (win, "press", self.press),
            (dictation.browser, "typing_place", lambda program: self.place),
            (dictation.time, "sleep", lambda seconds: None),
        ):
            patcher = patch.object(where, name, action)
            patcher.start()
            test.addCleanup(patcher.stop)

    def check(self, programs):
        if self.program not in programs:
            raise win.NotInFront

    def type(self, programs, text):
        self.check(programs)
        self.text += text
        if self.steal_after is not None and len(self.text) >= self.steal_after:
            self.program = "popup.exe"

    def press(self, programs, *keys):
        self.check(programs)
        if keys == (win.SHIFT, win.ENTER):
            self.text += "\n"
        elif keys == (win.ENTER,):
            self.text += "<sent>"
        elif keys == (dictation.BACKSPACE,):
            self.text = self.text[:-1]


class DictationTests(unittest.TestCase):

    def setUp(self):
        self.screen = Screen(self)
        self.typing = Dictation()

    def say(self, *sentences):
        return [self.typing.hear(sentence) for sentence in sentences][-1]

    def test_sentences(self):
        self.assertEqual(self.say("hello there.", "How are you?"), (True, ""))
        self.assertEqual(self.screen.text, "Hello there. How are you?")

    def test_long_text(self):
        words = "This is quite a long sentence that goes on for a while, " * 5
        self.say(words)
        self.assertEqual(self.screen.text, words.strip())

    def test_new_lines(self):
        self.say("Dear sir, new line I am ill today. New paragraph. thank you.", "New line.", "bye")
        self.assertEqual(self.screen.text, "Dear sir,\nI am ill today.\n\nThank you.\nBye")

    def test_words_that_only_look_like_commands(self):
        for text in ("We have a new line of phones.", "He told me to stop typing so loudly.",
                     "The next paragraph is boring.", "Stop the car.", "Please send it to my mom.",
                     "I scratched that yesterday."):
            self.assertEqual(understand(text), [("words", text)], text)

    def test_marks(self):
        self.assertEqual(understand("is it raining question mark"), [("words", "is it raining?")])
        self.assertEqual(understand("Wow, exclamation mark."), [("words", "Wow!")])

    def test_scratch_that(self):
        self.say("Hello there.", "This is wrong.", "Scratch that.")
        self.assertEqual(self.screen.text, "Hello there.")
        self.say("Delete that.", "scratch that", "Again.")
        self.assertEqual(self.screen.text, "Again.")

    def test_enter(self):
        self.say("I'm on my way.", "Send it.", "scratch that", "really")
        self.assertEqual(self.screen.text, "I'm on my way.<sent>Really")

    def test_stopping(self):
        for text in ("Stop typing.", "stop", "I'm done typing", "Stop dictation please",
                     "Hey Jarvis, stop typing."):
            self.assertFalse(Dictation().hear(text)[0], text)
        self.assertEqual(self.say("That is all. Stop typing."), (False, ""))
        self.assertEqual(self.screen.text, "That is all.")

    def test_places_it_never_types(self):
        for change in ({"own": True}, {"program": "windowsterminal.exe"}, {"program": ""},
                       {"place": "password"}, {"place": "no"}):
            typing = Dictation()
            with patch.multiple(self.screen, **change):
                go_on, problem = typing.hear("Secret words.")
                self.assertTrue(go_on and problem, change)
                self.assertEqual(self.screen.text, "")
                typing.hear("Press enter")
            # It is typed once the right box is clicked, but Enter was meant for then.
            self.assertEqual(typing.carry_on(), "")
            self.assertEqual(self.screen.text, "Secret words.")
            self.screen.text = ""

    def test_another_app_comes_to_the_front(self):
        self.say("One.")
        self.screen.program = "chat.exe"
        self.assertIn("Another app", self.say("Two.")[1])
        self.assertEqual(self.screen.text, "One.")
        self.screen.program = "notepad.exe"
        self.say("Three.")
        self.assertEqual(self.screen.text, "One. Two. Three.")
        self.screen.program = "chat.exe"
        self.say("Four.", "Type here.")
        self.assertEqual(self.screen.text, "One. Two. Three.Four.")

    def test_a_popup_in_the_middle(self):
        self.screen.steal_after = 60
        words = "Wonderful days " * 10
        self.assertTrue(self.say(words)[1])
        self.screen.steal_after, self.screen.program = None, "notepad.exe"
        self.assertEqual(self.typing.carry_on(), "")
        self.assertEqual(self.screen.text.split(), words.split())

    def test_waiting_words_can_be_scratched(self):
        self.screen.own = True
        self.say("One.", "Two.", "scratch that")
        self.assertEqual(self.typing.unwritten(), "One.")

    def test_ways_to_start(self):
        for text in ("write this down", "write that down", "Start typing", "start dictation", "type what I say",
                     "type everything i say", "type this", "voice typing", "take this down",
                     "start typing what I say", "type here"):
            self.assertTrue(START.fullmatch(text), text)
        self.assertEqual(START.fullmatch("start typing in notepad")["app"], "notepad")
        self.assertEqual(START_WITH_WORDS.fullmatch("Write this down: buy Milk.")["words"], "buy Milk.")
        for text in ("write a poem", "write this code in python for me and explain", "type hello",
                     "write down my number", "start typing speed test"):
            self.assertFalse(START.fullmatch(text), text)
        self.assertFalse(STOP.fullmatch("stop the music"))


class EngineTests(unittest.TestCase):

    setUpClass = test_assistant.AssistantTests.__dict__["setUpClass"]
    tearDownClass = test_assistant.AssistantTests.__dict__["tearDownClass"]
    said = test_assistant.AssistantTests.said

    def setUp(self):
        test_assistant.AssistantTests.setUp(self)
        self.screen = Screen(self)
        self.heard = []
        for name, value in (("typing", None), ("audio_available", True),
                            ("last_activity", voice.time.monotonic()),
                            ("say", lambda text, question=None: self.events.append(("assistant", text))),
                            ("listen", lambda: self.heard.pop(0) if self.heard else "")):
            patcher = patch.object(voice, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def talk(self, *heard):
        self.heard += heard
        for _ in range(len(self.heard) + 1):
            voice.run_once()

    def label(self):
        return json.loads([v for name, v in self.events if name == "typing"][-1])

    def test_from_start_to_stop(self):
        self.talk("Write this down.", "Buy milk.", "And eggs.")
        self.assertEqual(self.screen.text, "Buy milk. And eggs.")
        self.assertEqual(self.label(), {"on": True, "problem": ""})
        self.assertEqual([v for n, v in self.events if n == "state"][-1], "TYPING")
        self.talk("Stop typing.")
        self.assertIsNone(voice.typing)
        self.assertFalse(self.label()["on"])
        # None of it goes online or into the conversation.
        self.assertEqual((FakeGroq.requests, voice.history), ([], []))

    def test_words_right_away(self):
        self.talk("Write this down: meeting at five.")
        self.assertEqual(self.screen.text, "Meeting at five.")

    def test_a_question_in_between(self):
        self.talk("start typing", "One.", "Hey Jarvis, what time is it?", "Two.")
        self.assertIn("It's", self.said()[-1])
        self.assertEqual(self.screen.text, "One. Two.")

    def test_waits_for_the_right_place(self):
        self.screen.own = True
        self.talk("start typing", "Hello.")
        self.assertIn("Click", self.label()["problem"])
        self.screen.own = False
        self.talk()
        self.assertEqual(self.screen.text, "Hello.")
        self.assertEqual(self.label()["problem"], "")

    def test_nothing_is_lost_on_stopping(self):
        self.screen.own = True
        self.talk("start typing", "My idea.", "stop typing")
        self.assertIn("My idea.", self.said()[-1])

    def test_ends_by_itself(self):
        self.talk("start typing")
        voice.typing_until = 0
        self.talk()
        self.assertIsNone(voice.typing)
        self.talk("start typing")
        voice.toggle_awake()    # the orb
        self.talk()
        self.assertIsNone(voice.typing)
        self.assertTrue(voice.active)

    def test_in_an_app(self):
        self.talk("start typing in notepad", "Hi.")
        control.os.startfile.assert_called_once_with("notepad.exe")
        self.assertEqual(self.screen.text, "Hi.")

    def test_typing_one_thing_in_any_app(self):
        self.talk("type good morning everyone")
        self.assertEqual(self.screen.text, "good morning everyone")
        self.screen.program = "chrome.exe"
        with patch.object(control.browser, "type_text") as page:
            self.talk("type hello")
        page.assert_called_once_with("hello")

    def test_the_model_cannot_type(self):
        self.assertIn("type_here", control.USER_ONLY)
        self.assertFalse(voice.run_tool_call({"name": "type_here", "arguments": '{"text": "x"}'}).ok)
        self.assertEqual(self.screen.text, "")


if __name__ == "__main__":
    unittest.main()
