# ARVIS

A voice and text assistant for Windows. Say "Hey Jarvis" or type.

## Setup

1. Install Python 3.12 or 3.13.
2. In this folder, run `py -3.13 -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and put your Groq key in it.
   A free Gemini key from aistudio.google.com is optional. Gemini fills in when
   Groq's free limit runs out.
4. Start it with `.venv\Scripts\python main.py`.

## What it can do on the laptop

- Answer questions about recent things by searching the web: "who won the
  match?", "what are the top news stories today?"
- "What's the weather?" (set your city in Settings) or "weather in Delhi"
- Open any app in your Start menu, websites and folders, and search Google or YouTube
- "Open Brave" goes to its window if it is already open, also when minimised.
  "Open a new Brave window" opens another
- Close any app, but only after you say yes. Terminals stay open, because ARVIS
  may be running in one
- "Volume 50", "turn it down a bit", "brightness 70", "next song"
- "What time is it?", "how much battery do I have?"
- "Minimise the window", "show desktop", "lock my laptop"
- "Shut down the laptop", "restart" or "put the laptop to sleep", after you say yes.
  Then "cancel shutdown" within 20 seconds stops it
- "Stop" or "be quiet" makes it quiet, and "say that again" repeats the last answer
- "Take a screenshot" (saved in Pictures > ARVIS Screenshots)
- "Remind me in 20 minutes to drink water", "set a timer for 5 minutes",
  "remind me to call mom at 5 pm", "wake me up at 7"
- "Play Believer on Spotify" (works without Premium; Spotify comes to the front
  for a moment, so don't type until it starts) or "play Believer on YouTube"
- "Open my UniLoop project" (opens it in VS Code)
- "Study mode"
- Copy some text or an error, then say "explain this"
- In your browser: "click the third link", "click Sign in", "scroll down",
  "go back", "new tab", "search this site for shoes", "type hello"
- "Go to the YouTube tab", "tab 3", "close the Gmail tab", "close other tabs"
- "Show numbers" labels everything it can click; then say "click 12"
- "Turn on hand control", then use your hand in front of the camera (see below)
- "What's this error?" or "explain the code on my screen"
- "Remember that my exam is on Friday", "what do you remember about me?",
  "forget everything"

The full list is in `arvis/control/computer_control.py`; nothing else can run.

Timers only go off while ARVIS is running. Any you missed are announced the
next time it starts.

## The window

- **The orb** moves with your voice and ARVIS's. Click it to wake ARVIS, to send
  it back to sleep, or to stop it talking.
- **Screenshots** shows the latest ones. Click one to open it, or **Open
  folder** for all of them.
- **Reminders** and **Memory** list what is saved. The cross removes one.
- **Settings** changes the voice, talking speed, how easily it wakes, and when
  it goes back to sleep.

- **Ctrl+Alt+J** opens ARVIS from any app and wakes it. Change it with `hotkey`
  in `arvis_settings.json`.

## Keeping it running

In **Settings**, "Start with Windows" starts ARVIS hidden, with an icon near the
clock, and "Keep listening when I close the window" does the same for a normal
start. Right-click the icon to quit. If you move the ARVIS folder, turn "Start
with Windows" on again. Started this way there is no terminal, so messages,
including what you said, go to `arvis_data/arvis.log` until the next start.

## Typing by voice

Click where the text should go, in any app, and say "write this down" or "start
typing". ARVIS types what you say until you say "stop typing". A label at the top
of the screen shows that it is on. "Start typing in Notepad" opens the app first.

| Say this on its own | What happens |
|---|---|
| "New line", "new paragraph" | Starts one. Also works inside a sentence |
| "Scratch that" | Removes the last sentence |
| "Send it" or "press enter" | Presses Enter |
| "Hey Jarvis, ..." | Asks ARVIS something without typing it |
| "Type here" | Carries on in the app that is in front now |
| "Stop typing" | Finishes. So do clicking the orb and 90 quiet seconds |

If you switch to another app, your words wait until you go back. ARVIS doesn't
type into password boxes or terminals. "Type good morning" types just that. What
you say isn't sent online or kept in the conversation, unless you use cloud speech.

## Whispering

ARVIS hears quiet voices and whispers, also "Hey Jarvis". The first start
downloads a 2 MB model for this. While ARVIS itself is talking you need a normal
voice to interrupt it, or press Esc. If it reacts to a quiet TV or people further
away, turn off "Hear me when I whisper or talk quietly" in Settings.

## Only your voice

Say "learn my voice", or click **Learn my voice** in Settings. ARVIS shows 30
short sentences to read, some of them quietly or from further away, which takes
about three minutes. It asks for up to 10 more if your voice varies a lot. After
that it only replies to you.

- "Listen to everyone" and "only listen to me" switch it off and on.
- "Learn more of my voice" adds another round without starting over.
- "Learn my whisper" teaches it eight whispered sentences. A whisper sounds
  nothing like your normal voice, so without this it ignores your whispers while
  it only replies to you. Whispers are also easier to mix up between people.
- "Forget my voice" erases it.
- **Voice check** in Settings makes it stricter or more relaxed.

If it ignores you, type "listen to everyone"; typing always works. The terminal
shows how well each voice matched. This keeps the TV and other people from giving
commands, but it isn't a lock: a good recording of you could fool it.

## Hand control

Say "turn on hand control" or click the **Hand control** button. The first time,
it downloads an 8 MB model. Hold your hand up, facing the camera, and hold each
shape for a moment.

| Your hand | What happens |
|---|---|
| One finger up | Scrolls up, faster the longer you hold it |
| Two fingers up | Scrolls down |
| Three fingers up | Next browser tab, again every second |
| Open palm, held still for a second | Play or pause |
| Thumb and first finger touching, other fingers up, then move up or down | Volume |
| Fist | Stops ARVIS talking |

It scrolls the window you are using. You can see the camera in ARVIS's window,
and in a small preview in the corner while you use other apps. To stop, click
**Turn off** above the picture or say "turn off hand control". It also turns off
by itself after 3 minutes without a hand. Change that with `hand_control_minutes`,
and the camera with `camera`, in `arvis_settings.json`.

## Finger mouse

Say "finger mouse", or click the button under the camera picture. A ring shows
where you are pointing.

| Your hand | What happens |
|---|---|
| One finger up | Moves the pointer |
| Touch that finger with your thumb and let go | Clicks. Twice quickly is a double click |
| Two fingers up, or three | Scrolls down, or up |
| Open palm | Rests the pointer |

It works in every app and clicks whatever you point at, like a real mouse. Say
"finger mouse off" to go back to the usual gestures, or "turn off hand control"
to turn the camera off too.

## Your own voice

Set `voice` and `voice_speed` in `arvis_settings.json`. A speed of 0 is normal
and -10 is 10% slower. `.venv\Scripts\edge-tts --list-voices` lists them all.

## Your own wake phrases

Besides "Hey Jarvis", you can say "wakey wakey", "daddy's home" or "I need
you". Say only the phrase, wait for the answer, then give your command. Change
them, and the answers, under `wake_phrases` in `arvis_settings.json`. Phrases
of two or more unusual words work best. They need `"speech": "local"`.

## Your own modes and projects

Copy `arvis_settings.example.json` to `arvis_settings.json`, edit it and restart.

## Privacy

The AI model runs on Groq, and the voice comes from Microsoft. Without internet,
ARVIS uses the plainer voice built into Windows, and direct commands still work.

- **Your voice stays on the laptop.** "Hey Jarvis" and everything after it are
  recognised here. Only the text of what you said is sent to Groq. The first
  start downloads a 480 MB speech model; until it is ready, or if it can't be
  set up, your voice goes to Groq once "Hey Jarvis" is heard.
- **The Gemini backup** is only used if you add a key. Google may use what is sent
  on its free plan to improve its products, so ARVIS sends it your question and
  its own replies, but never your clipboard, screen or saved facts.
- **Browser control** finds links and buttons on the laptop, using the same Windows
  feature as screen readers. The page isn't sent anywhere; if you ask through the
  AI model, it gets the text of what was clicked. ARVIS only clicks and types in
  browsers, never fills in password boxes, and asks before pressing buttons such
  as Buy, Send or Delete. It can be turned off in Settings.
- **Your voice** is learned and checked on the laptop. ARVIS keeps numbers that
  describe it in `arvis_data/voiceprint.npz`, not the recordings, and never sends
  them anywhere.
- **Hand control** looks at the camera on the laptop only while it is on. Pictures
  are never saved or sent, and the preview is left out of ARVIS's screenshots. Only you can turn it on; the AI model can't.
- **Web answers** send a short search to search engines, and **the weather** sends
  the city to open-meteo.com.
- **After "Hey Jarvis"** ARVIS treats everything it hears as meant for it until
  you say "go to sleep", or after 5 quiet minutes. Change that in Settings.
- **Slow or old laptop?** The speech model uses about 1 GB of memory. Set
  `"speech": "cloud"` to use Groq instead, which has a daily limit.
- **Low on space?** Set `"speech_model_folder": "D:/arvis_models"` to keep the
  speech model on another drive. ARVIS moves it there the next time it starts.
- **"What's this error?"** sends one picture of your main screen to Groq. It is
  not saved on the laptop. Close anything private first.
- **Saved facts** are kept in `arvis_data/memory.json` and sent to Groq with
  each question. ARVIS refuses passwords it recognises.

"Explain this" sends the text you copied to Groq. ARVIS refuses text that looks
like a password or key, but it can't recognise every one.

## Where things are

| Place | What is in it |
|---|---|
| `main.py` | Starts ARVIS |
| `arvis/voice/` | Wake word, speech to text, the AI model and the voice |
| `arvis/control/` | Apps, browser, Spotify, weather, web answers, Windows startup |
| `arvis/vision/` | Finding your hand in the camera and reading gestures |
| `arvis/window/` | The window, the orb and the settings window |
| `arvis/storage/` | Settings, saved facts and reminders |
| `assets/` | The logo. Replace `arvis.ico` to change it |
| `tests/` | Automatic checks |
| `extras/` | Old files ARVIS doesn't use |
| `arvis_settings.json`, `.env`, `arvis_data/` | Your settings, keys and data. Not on GitHub |

## Groq's free limit

Groq's free plan has a limit per minute and per day. ARVIS answers common
commands itself, which uses none of it. For the rest, the terminal shows a line
such as `[GROQ] 3100 tokens, 2700 of them reused for free`. Only the tokens that
weren't reused count.

## Tests

`.venv\Scripts\python -m unittest discover tests` needs no key or microphone.

## Credits

"Hey Jarvis" detection uses a model from
[openWakeWord](https://github.com/dscripka/openWakeWord) by David Scripka,
licensed CC BY-NC-SA 4.0 (non-commercial use). It is downloaded on first start.

Speech recognition uses NVIDIA's
[Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2),
licensed CC BY 4.0, converted by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).

## If "Hey Jarvis" doesn't work

While waiting, the terminal prints a line every 15 seconds such as
`[MIC] Loudest sound 12.0%, best match 0.14 (wakes at 0.2)`.

- **Almost silent:** choose the right microphone in Windows sound settings and
  allow desktop apps to use it under Privacy & security > Microphone.
- **Loud enough but a low match:** lower `wake_threshold` in `arvis_settings.json`.
- **No such line:** the wake word isn't running. Look for `WAKE WORD ERROR` or
  `AUDIO ERROR` above it.
