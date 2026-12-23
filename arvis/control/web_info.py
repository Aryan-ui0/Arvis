"""Answers from the internet: web search summaries and the weather.

Neither needs an account or a key. Weather comes from open-meteo.com.
"""

import json
import urllib.request
from urllib.parse import urlencode

TIMEOUT = 6
RESULTS = 5
# The free AI plans limit how much can be sent, so only the start is kept.
SUMMARY_LENGTH = 400

SEARCH_ENGINES = "duckduckgo,brave,startpage,mojeek,yahoo,wikipedia"
NEWS_ENGINES = "duckduckgo,bing,yahoo"

GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"

SKY = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy",
    45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle",
    55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain",
    67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers",
    85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
    96: "thunderstorms with hail", 99: "thunderstorms with hail",
}


def search(query, news=False):
    """Return search results as text for the language model, or ""."""

    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    engine = DDGS(timeout=TIMEOUT)
    found = []

    if news:
        try:
            found = engine.news(query, max_results=RESULTS, backend=NEWS_ENGINES)
        except DDGSException:
            pass  # a normal search may still find it

    if not found:
        try:
            found = engine.text(query, max_results=RESULTS, backend=SEARCH_ENGINES)
        except DDGSException as error:
            print(f"\n[WEB] No results: {error}")
            return ""

    lines = []
    for item in found[:RESULTS]:
        link = item.get("href") or item.get("url") or ""
        date = f" ({item['date'][:10]})" if item.get("date") else ""
        body = " ".join((item.get("body") or "").split())[:SUMMARY_LENGTH]
        lines.append(f"{item.get('title', '')}{date} - {link}\n{body}")
    return "\n\n".join(lines)


def _get(address, **values):
    with urllib.request.urlopen(f"{address}?{urlencode(values)}", timeout=TIMEOUT) as reply:
        return json.load(reply)


def weather(place):
    """Describe the weather in a place, or return None if there is no such place."""

    places = _get(GEOCODING, name=place, count=1, language="en").get("results")
    if not places:
        return None

    spot = places[0]
    data = _get(
        FORECAST, latitude=spot["latitude"], longitude=spot["longitude"],
        current="temperature_2m,apparent_temperature,weather_code",
        daily="weather_code,temperature_2m_max,temperature_2m_min,"
              "precipitation_probability_max",
        timezone="auto", forecast_days=2
    )
    now, days = data["current"], data["daily"]

    def day(i):
        text = (f"{SKY.get(days['weather_code'][i], 'mixed weather')}, "
                f"{days['temperature_2m_min'][i]:.0f} to "
                f"{days['temperature_2m_max'][i]:.0f} degrees")
        rain = days["precipitation_probability_max"][i]
        return text + (f", {rain:.0f} percent chance of rain" if rain else "")

    warm, feels = round(now["temperature_2m"]), round(now["apparent_temperature"])
    felt = f", but it feels like {feels}" if abs(warm - feels) >= 3 else ""
    where = ", ".join(filter(None, (spot["name"], spot.get("country"))))
    return (
        f"In {where} it's {warm} degrees{felt}, with "
        f"{SKY.get(now['weather_code'], 'mixed weather')}. "
        f"Today: {day(0)}. Tomorrow: {day(1)}."
    )
