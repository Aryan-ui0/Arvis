
import os
import re
import io
import time
import asyncio
import queue
import threading
import wave
from computer_control import handle_command
import numpy as np
import pyaudio
import webrtcvad
import miniaudio
import edge_tts

from dotenv import load_dotenv
from groq import Groq
from pywebrtc_audio import AudioProcessor


# ==================================================
# CONFIGURATION
# ==================================================

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY missing from .env")

client = Groq(
    api_key=GROQ_API_KEY,
    timeout=20.0,
    max_retries=0
)

MODEL = "openai/gpt-oss-120b"
VOICE = "en-GB-RyanNeural"

MAX_UTTERANCE_SECONDS = 8

RATE = 16000
CHANNELS = 1
FRAME_MS = 10
FRAME_SIZE = RATE * FRAME_MS // 1000
FRAME_BYTES = FRAME_SIZE * 2

INTERRUPT_VAD_FRAMES = 12
END_SILENCE_FRAMES = 55
CAPTURE_TAIL_FRAMES = 40

audio_queue = queue.Queue(maxsize=1200)

# UI integration: the desktop app sets this callback and feeds typed commands.
ui_event_callback = None
typed_command_queue = queue.Queue()
shutdown_event = threading.Event()
microphone_enabled = threading.Event()
microphone_enabled.set()


def emit_ui_event(event, value=""):
    callback = ui_event_callback
    if callback:
        try:
            callback(event, value)
        except Exception as error:
            print("\\n[UI EVENT ERROR]", error)


def set_ui_callback(callback):
    global ui_event_callback
    ui_event_callback = callback


def submit_text(text):
    if text and text.strip():
        typed_command_queue.put(text.strip())


def set_microphone_enabled(enabled):
    if enabled:
        microphone_enabled.set()
    else:
        microphone_enabled.clear()


def stop_speaking():
    interrupt_event.set()
    with playback_lock:
        playback_buffer.clear()


def request_shutdown():
    shutdown_event.set()
    stop_speaking()

speaking_event = threading.Event()
interrupt_event = threading.Event()
playback_finished_event = threading.Event()
generation_done_event = threading.Event()

playback_finished_event.set()
generation_done_event.set()

playback_buffer = bytearray()
playback_lock = threading.Lock()

audio_processor = AudioProcessor(
    sample_rate=RATE,
    num_channels=CHANNELS,
    echo_cancellation=True,
    noise_suppression=True,
    high_pass_filter=True,
    auto_gain_control=False,
    stream_delay_ms=40
)


# ==================================================
# PERSONALITY
# ==================================================

SYSTEM_INSTRUCTION = """
You are ARVIS, Aryan's personal AI companion.

PERSONALITY:
- Friendly, relaxed, witty and intelligent.
- Talk naturally, like a close friend who happens to be extremely smart.
- Never sound like a corporate assistant.
- Use humour, sarcasm and playful remarks when appropriate.
- Don't start every response with "Certainly, sir".
- Keep normal conversations concise.
- Explain difficult concepts clearly when asked.
- Be supportive without being overly dramatic.
- Be serious when the situation requires it.

LANGUAGE:
- Speak exclusively in natural English.
- Understand and respond in English only.
- Never use Hindi or Hinglish.
- Never randomly switch languages.

RESPONSE STYLE:
- Keep normal responses short and direct.
- Usually answer in 1-3 sentences.
- Avoid unnecessary explanations.
- Do not repeat the user's question.
- Write naturally for spoken conversation.

CAPABILITIES:
- You can control the computer only through your available control module.
- Never claim to have opened, searched, changed, or executed anything unless the computer-control module confirms it.
- If a user asks for an action you cannot perform, explain that honestly.
"""

messages = [
    {"role": "system", "content": SYSTEM_INSTRUCTION}
]


# ==================================================
# AUDIO CALLBACK
# ==================================================

def create_audio_callback():

    vad = webrtcvad.Vad(3)

    interrupt_counter = 0
    capture_active = False
    silence_remaining = 0

    def audio_callback(in_data, frame_count, time_info, status):

        nonlocal interrupt_counter
        nonlocal capture_active
        nonlocal silence_remaining

        try:

            if in_data:
                near = np.frombuffer(in_data, dtype=np.int16)
            else:
                near = np.zeros(frame_count, dtype=np.int16)

            required_bytes = frame_count * 2

            with playback_lock:

                output = bytes(playback_buffer[:required_bytes])
                del playback_buffer[:required_bytes]

            if len(output) < required_bytes:
                output += bytes(required_bytes - len(output))

            far = np.frombuffer(output, dtype=np.int16)

            if near.size != far.size:
                near = np.resize(near, far.size)

            clean = audio_processor.process(near, far)
            clean = np.asarray(clean, dtype=np.int16)

            for start in range(0, len(clean) - FRAME_SIZE + 1, FRAME_SIZE):

                frame = clean[start:start + FRAME_SIZE]
                frame_bytes = frame.tobytes()

                is_speech = microphone_enabled.is_set() and vad.is_speech(frame_bytes, RATE)

                # INTERRUPT DETECTION

                if speaking_event.is_set():

                    if is_speech:
                        interrupt_counter += 1
                    else:
                        interrupt_counter = 0

                    if interrupt_counter >= INTERRUPT_VAD_FRAMES:
                        interrupt_event.set()

                else:
                    interrupt_counter = 0

                # SPEECH CAPTURE

                if is_speech:
                    capture_active = True
                    silence_remaining = CAPTURE_TAIL_FRAMES

                if capture_active:

                    if audio_queue.full():
                        try:
                            audio_queue.get_nowait()
                        except queue.Empty:
                            pass

                    try:
                        audio_queue.put_nowait(frame_bytes)
                    except queue.Full:
                        pass

                    if not is_speech:

                        silence_remaining -= 1

                        if silence_remaining <= 0:
                            capture_active = False

            # Playback is finished only when TTS generation
            # is complete AND no audio remains in the buffer.

            if speaking_event.is_set():

                if generation_done_event.is_set():

                    with playback_lock:

                        if not playback_buffer:
                            playback_finished_event.set()

            return output, pyaudio.paContinue

        except Exception as error:

            print("\nAUDIO CALLBACK ERROR:", error)

            return bytes(frame_count * 2), pyaudio.paContinue

    return audio_callback


# ==================================================
# AUDIO ENGINE
# ==================================================

def start_audio_engine():

    pa = pyaudio.PyAudio()

    callback = create_audio_callback()

    stream = pa.open(
        format=pyaudio.paInt16,
        channels=CHANNELS,
        rate=RATE,
        input=True,
        output=True,
        frames_per_buffer=FRAME_SIZE,
        stream_callback=callback
    )

    stream.start_stream()

    return pa, stream


# ==================================================
# TEXT TO SPEECH
# ==================================================

async def generate_voice(text):

    communicate = edge_tts.Communicate(
        text,
        VOICE,
        rate="+15%",
        pitch="-3Hz"
    )

    audio_parts = []

    async for chunk in communicate.stream():

        if chunk["type"] == "audio":
            audio_parts.append(chunk["data"])

    return b"".join(audio_parts)


def decode_tts_audio(mp3_data):

    decoded = miniaudio.decode(
        mp3_data,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=RATE
    )

    return np.asarray(decoded.samples, dtype=np.int16)


def add_audio_to_buffer(pcm):

    if interrupt_event.is_set():
        return

    with playback_lock:

        if not interrupt_event.is_set():
            playback_buffer.extend(pcm.tobytes())


# ==================================================
# STREAMING RESPONSE + SPEECH
# ==================================================


def speak_response(question):

    print("\nYOU:", question)
    emit_ui_event("user", question)
    emit_ui_event("state", "THINKING")

    messages.append({
        "role": "user",
        "content": question
    })

    full_answer = []
    sentence_buffer = []

    sentence_queue = queue.Queue()
    tts_errors = []

    interrupt_event.clear()
    playback_finished_event.clear()
    generation_done_event.clear()

    with playback_lock:
        playback_buffer.clear()

    speaking_event.set()

    # ------------------------------------------
    # TTS WORKER
    # ------------------------------------------

    def tts_worker():

        try:

            while True:

                sentence = sentence_queue.get()

                if sentence is None:
                    break

                if interrupt_event.is_set():
                    continue

                try:

                    print("[TTS] Generating:", sentence)

                    mp3_data = asyncio.run(
                        asyncio.wait_for(
                            generate_voice(sentence),
                            timeout=15
                        )
                    )

                    if interrupt_event.is_set():
                        continue

                    if not mp3_data:
                        continue

                    pcm = decode_tts_audio(mp3_data)

                    add_audio_to_buffer(pcm)
                    if len(pcm):
                        emit_ui_event("state", "SPEAKING")

                    print("[TTS] Audio ready.")

                except Exception as error:

                    tts_errors.append(str(error))
                    print("\nTTS ERROR:", error)

        finally:

            generation_done_event.set()

    worker = threading.Thread(
        target=tts_worker,
        daemon=True
    )

    worker.start()

    response = None

    try:

        # --------------------------------------
        # GROQ STREAMING
        # --------------------------------------

        print("[GROQ] Sending request...")

        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.7,
            max_completion_tokens=350,
            stream=True
        )

        print("[GROQ] Connected.")

        for chunk in response:

            if interrupt_event.is_set():
                break

            delta = chunk.choices[0].delta.content

            if not delta:
                continue

            full_answer.append(delta)
            sentence_buffer.append(delta)

            current_text = "".join(sentence_buffer)

            parts = re.split(
                r"(?<=[.!?])\s+",
                current_text
            )

            if len(parts) > 1:

                for sentence in parts[:-1]:

                    sentence = sentence.strip()

                    if sentence and not interrupt_event.is_set():
                        sentence_queue.put(sentence)

                sentence_buffer = [parts[-1]]

        # --------------------------------------
        # REMAINING SENTENCE
        # --------------------------------------

        remaining = "".join(sentence_buffer).strip()

        if remaining and not interrupt_event.is_set():
            sentence_queue.put(remaining)

    except Exception as error:

        print("\nGROQ ERROR:", error)

        if not full_answer and not interrupt_event.is_set():

            fallback = (
                "I'm having trouble connecting right now. "
                "Give me a moment."
            )

            full_answer.append(fallback)
            sentence_queue.put(fallback)

    finally:

        if response is not None:
            try:
                response.close()
            except Exception:
                pass

        # Tell TTS worker there are no more sentences.
        sentence_queue.put(None)

        # Wait for TTS to finish generating audio.
        worker.join(timeout=45)

        if worker.is_alive():

            print("\n[TIMEOUT] TTS worker took too long.")

            interrupt_event.set()

        answer = "".join(full_answer).strip()

        if answer:

            messages.append({
                "role": "assistant",
                "content": answer
            })

            if len(messages) > 21:
                messages[:] = [messages[0]] + messages[-20:]

            print("\nARVIS:", answer)
            emit_ui_event("assistant", answer)

        # --------------------------------------
        # WAIT FOR PLAYBACK
        # --------------------------------------

        if not interrupt_event.is_set() and not worker.is_alive():

            deadline = time.time() + 30

            while time.time() < deadline:

                if playback_finished_event.wait(0.05):
                    break

                if interrupt_event.is_set():
                    break

            else:

                print("\n[WARNING] Playback timed out.")

        if interrupt_event.is_set():

            print("\n[INTERRUPTED] ARVIS stopped speaking.")

        with playback_lock:
            playback_buffer.clear()

        speaking_event.clear()
        interrupt_event.clear()

        generation_done_event.set()
        playback_finished_event.set()
        if not shutdown_event.is_set():
            emit_ui_event("state", "LISTENING")


# ==================================================
# SPEECH RECOGNITION
# ==================================================

def get_utterance():

    frames = []
    silence_frames = 0

    max_frames = MAX_UTTERANCE_SECONDS * 100

    vad = webrtcvad.Vad(3)

    try:

        first_frame = audio_queue.get(timeout=1.2)
        frames.append(first_frame)

        if vad.is_speech(first_frame, RATE):
            silence_frames = 0
        else:
            silence_frames = 1

        while len(frames) < max_frames:

            try:
                frame = audio_queue.get(timeout=1.0)

            except queue.Empty:
                break

            frames.append(frame)

            is_speech = vad.is_speech(frame, RATE)

            if is_speech:
                silence_frames = 0
            else:
                silence_frames += 1

            if silence_frames >= END_SILENCE_FRAMES:
                break

        if not frames:
            return None

        audio_bytes = b"".join(frames)

        return np.frombuffer(audio_bytes, dtype=np.int16)

    except queue.Empty:
        return None


def transcribe_audio(samples):

    if samples is None or len(samples) == 0:
        return ""

    try:

        wav_buffer = io.BytesIO()

        with wave.open(wav_buffer, "wb") as wav:

            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(RATE)
            wav.writeframes(samples.tobytes())

        transcription = client.audio.transcriptions.create(
            file=("speech.wav", wav_buffer.getvalue()),
            model="whisper-large-v3",
            language="en",
            response_format="verbose_json",
            temperature=0
        )

        text = transcription.text.strip()

        if text:
            print(f"\nYOU (English): {text}")

        return text

    except Exception as error:

        print("\nWHISPER ERROR:", error)

        return ""


def listen():

    samples = get_utterance()

    if samples is None:
        return ""

    return transcribe_audio(samples)


# ==================================================
# WAKE WORD
# ==================================================

def is_wake_word(text):

    normalized = re.sub(
        r"[^a-z ]",
        "",
        text.lower()
    ).strip()

    patterns = [
        r"\bhey\s+jarvis\b",
        r"\bhey\s+jervis\b",
        r"\bhey\s+jarv(?:is)?\b"
    ]

    return any(
        re.search(pattern, normalized)
        for pattern in patterns
    )


def remove_wake_word(text):

    return re.sub(
        r"\bhey\s+j(?:a)?r?v?i?s\b",
        "",
        text,
        count=1,
        flags=re.IGNORECASE
    ).strip(" ,.!?")

def execute_computer_command(text):

    result = handle_command(text)

    if result:
        print("\n[COMPUTER CONTROL]", result)
        speak_response(result)
        return True

    return False
# ==================================================
# MAIN SYSTEM
# ==================================================

def start_arvis():

    # Start deafened: only the wake phrase is acted on until activated.
    active = False

    print("\n" + "=" * 50)
    print("                 A R V I S")
    print("=" * 50)

    print("Brain       : GROQ (Streaming)")
    print("Voice       : British English")
    print("Recognition : Whisper (English only)")
    print("Echo Cancel : WebRTC AEC3")
    print("Wake Word   : Hey Jarvis")
    print("Interrupt   : Voice Activity Detection")
    print("Response    : Sentence-by-sentence TTS")

    print("\nInitializing audio engine...")

    pa, stream = start_audio_engine()

    print("Audio engine ready.")
    print("\nDEAFENED: say 'Hey Jarvis' to activate me.\n")
    emit_ui_event("state", "DEAFENED")

    try:

        emit_ui_event("state", "DEAFENED")
        while not shutdown_event.is_set():

            # Text typed into the desktop interface is handled by the same
            # command/conversation pipeline as recognized speech.
            try:
                typed_text = typed_command_queue.get_nowait()
            except queue.Empty:
                typed_text = None

            if typed_text:
                active = True
                emit_ui_event("state", "THINKING")
                if not execute_computer_command(typed_text):
                    speak_response(typed_text)
                continue

            text = listen()

            if not text:
                continue

            normalized = text.lower()

            # WAKE WORD MODE

            if not active:

                if is_wake_word(text):

                    active = True
                    emit_ui_event("state", "LISTENING")

                    command = remove_wake_word(text)

                    if command:
                        if not execute_computer_command(command):
                            speak_response(command)
                    else:
                        speak_response("Yes? What do you need?")

                continue

            # ACTIVE CONVERSATION MODE

            if any(
                phrase in normalized
                for phrase in [
                    "jarvis switch off",
                    "switch off jarvis",
                    "jarvis deafen",
                    "deafen yourself jarvis",
                    "goodbye jarvis",
                    "go to sleep",
                    "standby mode"
                ]
            ):

                speak_response(
                    "Understood. I'm deafening myself. Say Hey Jarvis when you need me."
                )

                active = False
                emit_ui_event("state", "DEAFENED")
                print("\n[DEAFENED] Say Hey Jarvis to activate me.")
                continue

            if "reset memory" in normalized:

                messages[:] = [
                    {
                        "role": "system",
                        "content": SYSTEM_INSTRUCTION
                    }
                ]

                speak_response(
                    "Fresh start. What are we talking about?"
                )

                continue

            if execute_computer_command(text):
                continue

            speak_response(text)

    finally:

        print("\nShutting down audio engine...")

        speaking_event.clear()
        interrupt_event.set()

        stream.stop_stream()
        stream.close()

        pa.terminate()


# ==================================================
# START ARVIS
# ==================================================

if __name__ == "__main__":

    try:
        start_arvis()

    except KeyboardInterrupt:

        print("\n\nARVIS: Shutting down. See you later!")

    except Exception as error:

        print("\nSYSTEM ERROR:", error)
