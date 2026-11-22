import logging
import sys
from pathlib import Path

from dotenv import load_dotenv
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
load_dotenv(BASE_DIR / ".env")

import os


def send(token, chat_id, text, timeout=5):
    if not token or not chat_id:
        return False, "Telegram credentials are not configured"
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=timeout,
        )
        response.raise_for_status()
        return True, "Test message sent"
    except requests.RequestException as error:
        return False, f"Telegram request failed: {error}"


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    sent, message = send(token, chat_id, "CampusPulse Telegram test message")
    print(message)
    if not sent:
        logging.error(message)

    failure_sent, failure_message = send(
        "invalid-token-for-campuspulse-test",
        chat_id or "0",
        "This message should fail",
    )
    print(f"Invalid-token path: {failure_message}")
    if failure_sent:
        logging.warning("Invalid token unexpectedly succeeded")
    else:
        logging.info("Invalid-token failure handled without crashing")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
