
import asyncio
import edge_tts
import pygame
import os

VOICE = "en-GB-RyanNeural"

async def speak(text):
    communicate = edge_tts.Communicate(
        text,
        VOICE,
        rate="-10%",
        pitch="-5Hz"
    )

    await communicate.save("arvis_voice.mp3")

    pygame.mixer.init()
    pygame.mixer.music.load("arvis_voice.mp3")
    pygame.mixer.music.play()

    while pygame.mixer.music.get_busy():
        pygame.time.Clock().tick(20)

    pygame.mixer.quit()
    os.remove("arvis_voice.mp3")


asyncio.run(
    speak("Good evening, sir. All systems are operational. How may I assist you?")
)
