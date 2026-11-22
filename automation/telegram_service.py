import requests
import logging


def telegram_status(token="", chat_id=""):
    return {"configured": bool(token and chat_id), "sent": False}


def send_message(message, token="", chat_id="", timeout=5):
    if not token or not chat_id:
        return {"configured": False, "sent": False, "message": "Telegram credentials are not configured"}
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message},
            timeout=timeout,
        )
        response.raise_for_status()
        return {"configured": True, "sent": True}
    except requests.RequestException as error:
        logging.getLogger(__name__).error("Telegram delivery failed: %s", error)
        return {"configured": True, "sent": False,
                "message": "Telegram delivery failed"}
