# ARVIS

A voice and text assistant for Windows. Say "Hey Jarvis" or type.

## Setup

1. Install Python 3.12 or 3.13.
2. In this folder, run `py -3.13 -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and put your Groq key in it.
4. Start it with `.venv\Scripts\python main.py`.

## What it can do on the laptop

Open apps, websites and folders, search Google, change the volume, control
media, and report CPU, memory and battery. It can also close apps, but always
asks first. The full list is in `computer_control.py`; nothing else can run.

## Privacy

Speech recognition and the AI model run on Groq, and the voice comes from
Microsoft. While the microphone is on, speech it picks up is sent to Groq, even
before "Hey Jarvis", because that is how the wake phrase is recognised. Turn the
microphone off in the window to stop this.

## Tests

`.venv\Scripts\python -m unittest discover tests` needs no key or microphone.
