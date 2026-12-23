# ARVIS

A voice and text assistant for Windows. Say "Hey Jarvis" or type.

## Setup

1. Install Python 3.12 or 3.13.
2. In this folder, run `py -3.13 -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and put your Groq key in it.
4. Start it with `.venv\Scripts\python main.py`.

## What it can do on the laptop

- Open apps, websites and folders, and search Google
- Close apps, but only after you say yes
- Volume, media keys, and CPU, memory and battery levels
- "Take a screenshot" (saved in Pictures > ARVIS Screenshots)
- "Remind me in 20 minutes to drink water", "set a timer for 5 minutes"
- "Play Believer on YouTube"
- "Open my UniLoop project" (opens it in VS Code)
- "Study mode"
- Copy some text or an error, then say "explain this"

The full list is in `computer_control.py`; nothing else can run.

Timers only go off while ARVIS is running. Any you missed are announced the
next time it starts.

## Your own modes and projects

Copy `arvis_settings.example.json` to `arvis_settings.json`, edit it and restart.

## Privacy

Speech recognition and the AI model run on Groq, and the voice comes from
Microsoft. While the microphone is on, speech it picks up is sent to Groq, even
before "Hey Jarvis", because that is how the wake phrase is recognised. Turn the
microphone off in the window to stop this.

"Explain this" sends the text you copied to Groq. ARVIS refuses text that looks
like a password or key, but it can't recognise every one.

## Tests

`.venv\Scripts\python -m unittest discover tests` needs no key or microphone.
