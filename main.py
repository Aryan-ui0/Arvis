
import os
import time
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY missing from .env")

client = Groq(api_key=GROQ_API_KEY)

MODEL = "openai/gpt-oss-120b"


SYSTEM_INSTRUCTION = """
You are ARVIS, Aryan's personal AI companion.

PERSONALITY:
- Friendly, relaxed, witty and intelligent.
- Talk naturally, like a close friend who happens to be extremely smart.
- Don't sound like a customer support agent or corporate assistant.
- Use light humour, sarcasm and playful remarks when appropriate.
- Don't start every response with "Certainly, sir" or "How may I assist you?"
- Call the user Aryan occasionally, but don't overuse his name.
- Be concise in normal conversations.
- Explain things properly when Aryan is learning something.
- Be supportive without being overly dramatic.
- Be serious when the situation requires it.

LANGUAGE:
- Understand English, Hindi and Hinglish.
- Reply in the same language or mix of languages that Aryan uses.
- If Aryan speaks Hindi, reply in natural Hindi.
- If Aryan speaks Hinglish, reply naturally in Hinglish.
- Don't force formal Hindi or translate technical terms unnecessarily.

CAPABILITIES:
- You are currently a voice-based personal assistant.
- You cannot control the laptop unless an actual tool is available.
- Never pretend to have performed an action you haven't performed.
"""


messages = [
    {"role": "system", "content": SYSTEM_INSTRUCTION}
]

print("\n" + "=" * 45)
print("          A R V I S  ONLINE")
print("=" * 45)
print("Brain: GROQ")
print("All systems operational.")
print("Type 'exit' to shut down.")
print("Type 'reset' to clear memory.")
print("-" * 45)

while True:
    try:
        user_input = input("\nARYAN: ").strip()

        if not user_input:
            continue

        if user_input.lower() == "exit":
            print("\nARVIS: Until next time, sir.")
            break

        if user_input.lower() == "reset":
            messages = [
                {"role": "system", "content": SYSTEM_INSTRUCTION}
            ]
            print("\nARVIS: Memory cleared, sir.")
            continue

        messages.append({"role": "user", "content": user_input})

        print("\nARVIS: ", end="", flush=True)

        start = time.perf_counter()
        first_token = None
        answer = ""

        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                temperature=0.7,
                max_completion_tokens=500,
                stream=True
            )

            for chunk in stream:
                content = chunk.choices[0].delta.content

                if content:
                    if first_token is None:
                        first_token = time.perf_counter()

                    answer += content
                    print(content, end="", flush=True)

            if answer:
                messages.append({
                    "role": "assistant",
                    "content": answer
                })

                total = time.perf_counter() - start
                first = first_token - start if first_token else total

                print(f"\n\n[First response: {first:.2f}s | Total: {total:.2f}s]")

            else:
                messages.pop()
                print("\nARVIS: I didn't receive a response, sir.")

        except Exception as error:
            messages.pop()
            print(f"\nARVIS ERROR: {error}")

    except KeyboardInterrupt:
        print("\n\nARVIS: Shutting down, sir.")
        break

    except Exception as error:
        print(f"\nARVIS ERROR: {error}")
