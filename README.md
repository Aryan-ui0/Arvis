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
- "What's this error?" or "explain the code on my screen"
- "Remember that my exam is on Friday", "what do you remember about me?",
  "forget everything"

The full list is in `computer_control.py`; nothing else can run.

Timers only go off while ARVIS is running. Any you missed are announced the
next time it starts.

## Your own modes and projects

Copy `arvis_settings.example.json` to `arvis_settings.json`, edit it and restart.

## Privacy

Speech recognition and the AI model run on Groq, and the voice comes from
Microsoft.

- **Before "Hey Jarvis":** the wake phrase is recognised on your laptop. Sound
  is sent to Groq only after it is heard, starting about two seconds before.
- **After "Hey Jarvis":** everything the microphone picks up is sent to Groq
  until you say "go to sleep". Set `auto_sleep_minutes` in
  `arvis_settings.json` to do this automatically.
- **"What's this error?"** sends one picture of your main screen to Groq. It is
  not saved on the laptop. Close anything private first.
- **Saved facts** are kept in `arvis_data/memory.json` and sent to Groq with
  each question. ARVIS refuses passwords it recognises.

"Explain this" sends the text you copied to Groq. ARVIS refuses text that looks
like a password or key, but it can't recognise every one.

## Tests

`.venv\Scripts\python -m unittest discover tests` needs no key or microphone.

## Credits

"Hey Jarvis" detection uses a model from
[openWakeWord](https://github.com/dscripka/openWakeWord) by David Scripka,
licensed CC BY-NC-SA 4.0 (non-commercial use). It is downloaded on first start.

## If "Hey Jarvis" doesn't work

While waiting, the terminal prints a line every 15 seconds such as
`[MIC] Loudest sound 12.0%, best match 0.24 (wakes at 0.3)`.

- **Almost silent:** choose the right microphone in Windows sound settings and
  allow desktop apps to use it under Privacy & security > Microphone.
- **Loud enough but a low match:** lower `wake_threshold` in `arvis_settings.json`.
- **No such line:** the wake word isn't running. Look for `WAKE WORD ERROR` or
  `AUDIO ERROR` above it.
