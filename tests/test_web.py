"""Tests for web answers and the weather. Run with: python tests/test_web.py"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ddgs.exceptions import DDGSException

from arvis.control import computer_control as control
from arvis.control import web_info

PLACE = {"results": [{"name": "Delhi", "country": "India", "latitude": 28.6, "longitude": 77.2}]}
REPORT = {
    "current": {"temperature_2m": 11.6, "apparent_temperature": 8.1, "weather_code": 45},
    "daily": {"weather_code": [45, 61], "temperature_2m_max": [21.4, 19.0],
              "temperature_2m_min": [7.8, 9.2], "precipitation_probability_max": [0, 60]},
}


class WebTests(unittest.TestCase):

    def test_weather(self):
        with patch.object(web_info, "_get", side_effect=[PLACE, REPORT]):
            self.assertEqual(
                web_info.weather("delhi"),
                "In Delhi, India it's 12 degrees, but it feels like 8, with fog. "
                "Today: fog, 8 to 21 degrees. "
                "Tomorrow: light rain, 9 to 19 degrees, 60 percent chance of rain.")
        with patch.object(web_info, "_get", return_value={}):
            self.assertIsNone(web_info.weather("nowhere"))

    def test_weather_phrases(self):
        with patch.dict(control.SETTINGS, city="Pune"), \
                patch.object(web_info, "weather", side_effect=lambda place: place):
            for text, place in (
                ("What's the weather?", "Pune"), ("weather", "Pune"),
                ("how's the weather today", "Pune"), ("what's the weather like tomorrow", "Pune"),
                ("weather for tomorrow", "Pune"), ("Jarvis, what is the temperature outside?", "Pune"),
                ("what's the weather in New York", "new york"),
                ("weather in delhi tomorrow", "delhi"),
                ("what's the weather today in Mumbai right now", "mumbai"),
            ):
                self.assertEqual(control.handle_command(text).message, place, text)
            for text in ("what's the weather in the evening", "what's the temperature of the sun",
                         "I like the weather", "is weather important for crops"):
                self.assertIsNone(control.handle_command(text), text)

    def test_weather_problems(self):
        with patch.dict(control.SETTINGS, city=""):
            self.assertIn("Which city", control.handle_command("weather").message)
        with patch.object(web_info, "weather", side_effect=OSError("offline")):
            self.assertFalse(control.handle_command("weather in delhi").ok)
        with patch.object(web_info, "weather", return_value=None):
            self.assertIn("couldn't find", control.handle_command("weather in qqq").message)

    def test_search(self):
        page = {"title": "Final", "href": "https://a.com", "body": "word  " * 400}
        news = {"title": "Won", "url": "https://b.com", "body": "x", "date": "2026-12-23T01:02"}
        with patch("ddgs.DDGS") as engine:
            text = engine.return_value.text
            text.return_value = [page] * 9
            engine.return_value.news.return_value = [news]
            found = web_info.search("cup final")
            self.assertEqual(found.count("https://a.com"), web_info.RESULTS)
            self.assertLess(len(found), 2500)
            self.assertEqual(text.call_args.kwargs["backend"], web_info.SEARCH_ENGINES)
            self.assertIn("Won (2026-12-23) - https://b.com", web_info.search("cup", news=True))
            text.side_effect = DDGSException("none")
            engine.return_value.news.side_effect = DDGSException("none")
            self.assertEqual(web_info.search("cup", news=True), "")
            self.assertFalse(control.execute_action("look_up", {"query": "cup"}).ok)

    def test_search_engines_exist(self):
        from ddgs.engines import ENGINES
        self.assertLessEqual(set(web_info.SEARCH_ENGINES.split(",")), set(ENGINES["text"]))
        self.assertLessEqual(set(web_info.NEWS_ENGINES.split(",")), set(ENGINES["news"]))

    def test_look_up_is_answered_and_search_opens_the_browser(self):
        self.assertIsNone(control.handle_command("look up the tallest building"))
        with patch.object(control.webbrowser, "open", return_value=True) as browser:
            control.handle_command("search for cats")
        browser.assert_called_once()


if __name__ == "__main__":
    unittest.main()
