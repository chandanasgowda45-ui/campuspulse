import logging
import os
import re
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

logger = logging.getLogger("ai_client")


class AIProviderError(Exception):
    """Raised when all configured AI providers fail."""
    pass


def _sanitize_sensitive_text(text):
    """Redact credentials and sensitive assignments before sending text to providers."""
    if not text:
        return text
    sanitized = re.sub(
        r"(?i)\b(password|passwd|password_hash|token|api[_ -]?key|secret)\b\s*[:=]\s*[^\s,;]+",
        "[REDACTED]",
        str(text),
    )
    sanitized = re.sub(
        r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+",
        r"\1[REDACTED]",
        sanitized,
    )
    sanitized = re.sub(
        r"(?i)([?&](?:key|token|api_key|password)=)[^&\s]+",
        r"\1[REDACTED]",
        sanitized,
    )
    return sanitized


def _clean_reasoning_and_markdown(text: str) -> str:
    """Strip reasoning blocks (e.g., <thought>...</thought> or leading thoughts) if present."""
    if not text:
        return ""
    # Strip <thought>...</thought> or <reasoning>...</reasoning> blocks if emitted
    cleaned = re.sub(r"<(thought|reasoning|think)>.*?</\1>", "", text, flags=re.DOTALL)
    return cleaned.strip()


def call_openrouter(prompt: str, system: str = None, api_key: str = None, model: str = None, timeout: int = 10):
    """Call OpenRouter chat completions API."""
    prompt = _sanitize_sensitive_text(prompt)
    system = _sanitize_sensitive_text(system)
    key = api_key or os.getenv("OPENROUTER_API_KEY", "") or os.getenv("AI_API_KEY", "")
    if not key:
        raise ValueError("OPENROUTER_API_KEY is not configured")

    mod = model or os.getenv("OPENROUTER_MODEL") or os.getenv("AI_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b:free"
    url = os.getenv("OPENROUTER_API_URL") or os.getenv("AI_API_URL") or "https://openrouter.ai/api/v1/chat/completions"

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:5000",
        "X-Title": "CampusPulse",
    }

    payload = {
        "model": mod,
        "messages": messages,
        "max_tokens": 1000,
        "temperature": 0.2,
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()

    choices = data.get("choices") or []
    if not choices:
        raise ValueError("OpenRouter returned no choices")

    content = choices[0].get("message", {}).get("content", "")
    content = _clean_reasoning_and_markdown(content)
    if not content:
        raise ValueError("OpenRouter returned empty message content")

    return content


def call_gemini(prompt: str, system: str = None, api_key: str = None, model: str = None, timeout: int = 10):
    """Call Google Gemini REST API (v1beta) directly via HTTPS, trying x-goog-api-key header or ?key= param."""
    prompt = _sanitize_sensitive_text(prompt)
    system = _sanitize_sensitive_text(system)
    key = api_key or os.getenv("GEMINI_API_KEY", "")
    if not key:
        raise ValueError("GEMINI_API_KEY is not configured")

    mod = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    if mod.startswith("models/"):
        mod = mod.replace("models/", "", 1)

    contents = []
    if system:
        contents.append({
            "role": "user",
            "parts": [{"text": f"SYSTEM INSTRUCTION: {system}\n\nUSER PROMPT: {prompt}"}]
        })
    else:
        contents.append({
            "role": "user",
            "parts": [{"text": prompt}]
        })

    payload = {
        "contents": contents,
        "generationConfig": {
            "maxOutputTokens": 1000,
            "temperature": 0.2,
        }
    }

    # First attempt: header-based authentication (x-goog-api-key)
    base_url = (os.getenv("GEMINI_API_URL") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    url_no_key = f"{base_url}/models/{mod}:generateContent"
    headers = {
        "x-goog-api-key": key,
        "Content-Type": "application/json"
    }

    try:
        resp = requests.post(url_no_key, headers=headers, json=payload, timeout=timeout)
        if resp.status_code in {400, 401, 403}:
            # Fall back to query parameter ?key=
            url_with_key = f"{url_no_key}?key={key}"
            resp = requests.post(url_with_key, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        # Check if error message contains the key and redact it
        err_msg = str(exc)
        if key and key in err_msg:
            err_msg = err_msg.replace(key, "[REDACTED]")
        raise ValueError(f"Gemini API request failed: {err_msg}") from exc

    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates")

    parts = candidates[0].get("content", {}).get("parts") or []
    if not parts:
        raise ValueError("Gemini returned empty parts")

    text = "".join(p.get("text", "") for p in parts)
    text = _clean_reasoning_and_markdown(text)
    if not text:
        raise ValueError("Gemini returned empty text")

    return text


def ask_ai(prompt: str, system: str = None, force_provider: str = None,
           openrouter_key: str = None, gemini_key: str = None, timeout: int = 10):
    """
    Unified AI query function with automatic fallback.
    Tries OpenRouter first. If it fails for any reason (HTTP error, timeout,
    rate limit, empty content, or missing key), falls back to Google Gemini.
    
    Returns (response_text, provider_name).
    """
    errors = []

    # If forced to specific provider
    if force_provider == "gemini":
        try:
            ans = call_gemini(prompt, system=system, api_key=gemini_key, timeout=timeout)
            logger.info("answered by gemini (forced)")
            return ans, "gemini"
        except Exception as exc:
            msg = f"Gemini error: {type(exc).__name__}: {exc}"
            logger.warning(msg)
            raise AIProviderError(msg) from exc

    if force_provider == "openrouter":
        try:
            ans = call_openrouter(prompt, system=system, api_key=openrouter_key, timeout=timeout)
            logger.info("answered by openrouter (forced)")
            return ans, "openrouter"
        except Exception as exc:
            msg = f"OpenRouter error: {type(exc).__name__}: {exc}"
            logger.warning(msg)
            raise AIProviderError(msg) from exc

    # Default flow: 1. Try OpenRouter
    try:
        ans = call_openrouter(prompt, system=system, api_key=openrouter_key, timeout=timeout)
        logger.info("answered by openrouter")
        return ans, "openrouter"
    except Exception as exc:
        err_str = f"OpenRouter failed ({type(exc).__name__}: {exc})"
        logger.warning("%s. Falling back to Gemini...", err_str)
        errors.append(err_str)

    # 2. Try Gemini
    try:
        ans = call_gemini(prompt, system=system, api_key=gemini_key, timeout=timeout)
        logger.info("answered by gemini (fallback)")
        return ans, "gemini"
    except Exception as exc:
        err_str = f"Gemini failed ({type(exc).__name__}: {exc})"
        logger.warning(err_str)
        errors.append(err_str)

    # Both failed
    full_err_message = "All AI providers failed: " + "; ".join(errors)
    logger.error(full_err_message)
    raise AIProviderError(full_err_message)


def _classify_http_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if "401" in msg or "unauthorized" in msg or "403" in msg:
        return "unauthorized (401)"
    if "429" in msg or "rate limit" in msg or "quota" in msg:
        return "quota or rate limit (429)"
    if "timeout" in msg or "timed out" in msg:
        return "timeout"
    return "network error"


def diagnose_providers(timeout: int = 5):
    """Safely test each configured AI provider with a minimal request. Never returns key values."""
    results = []
    or_key = os.getenv("OPENROUTER_API_KEY", "") or os.getenv("AI_API_KEY", "")
    if not or_key:
        results.append({"provider": "openrouter", "key_present": False, "status": "not configured"})
    else:
        try:
            call_openrouter("Reply OK", timeout=timeout)
            results.append({"provider": "openrouter", "key_present": True, "status": "ok"})
        except Exception as exc:
            results.append({"provider": "openrouter", "key_present": True, "status": _classify_http_error(exc)})

    gem_key = os.getenv("GEMINI_API_KEY", "")
    if not gem_key:
        results.append({"provider": "gemini", "key_present": False, "status": "not configured"})
    else:
        try:
            call_gemini("Reply OK", timeout=timeout)
            results.append({"provider": "gemini", "key_present": True, "status": "ok"})
        except Exception as exc:
            results.append({"provider": "gemini", "key_present": True, "status": _classify_http_error(exc)})

    return results
