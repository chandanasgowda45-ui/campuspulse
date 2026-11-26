import os
import sys
from dotenv import load_dotenv

load_dotenv()

from ai_client import ask_ai, AIProviderError


def run_tests():
    print("=" * 60)
    print("Testing CampusPulse AI Unified Client with Fallback")
    print("=" * 60)

    # 1. Standard test (OpenRouter first, fallback to Gemini if OpenRouter fails)
    print("\n--- Test 1: Standard ask_ai call (Default Priority) ---")
    try:
        reply, provider = ask_ai("Say hello in one short sentence.")
        print(f"SUCCESS! Answered by: {provider}")
        print(f"Reply: {reply}")
    except AIProviderError as err:
        print(f"FAILED: {err}")

    # 2. Test OpenRouter individually
    print("\n--- Test 2: Force OpenRouter ---")
    try:
        reply, provider = ask_ai("Say hello in one short sentence.", force_provider="openrouter")
        print(f"SUCCESS! Answered by: {provider}")
        print(f"Reply: {reply}")
    except AIProviderError as err:
        print(f"OpenRouter test failed as expected or due to network/key: {err}")

    # 3. Test Fallback by passing invalid OpenRouter key
    print("\n--- Test 3: Fallback Simulation (Invalid OpenRouter Key -> Gemini) ---")
    try:
        reply, provider = ask_ai(
            "Say hello in one short sentence.",
            openrouter_key="sk-or-invalid-key-for-testing",
        )
        print(f"SUCCESS! Answered by: {provider} (Fallback correctly triggered)")
        print(f"Reply: {reply}")
    except AIProviderError as err:
        print(f"Fallback test failed (both failed or Gemini key unconfigured): {err}")

    # 4. Test Gemini individually
    print("\n--- Test 4: Force Gemini ---")
    try:
        reply, provider = ask_ai("Say hello in one short sentence.", force_provider="gemini")
        print(f"SUCCESS! Answered by: {provider}")
        print(f"Reply: {reply}")
    except AIProviderError as err:
        print(f"Gemini test result: {err}")

    print("\n" + "=" * 60)
    print("Test run complete.")
    print("=" * 60)


if __name__ == "__main__":
    run_tests()
