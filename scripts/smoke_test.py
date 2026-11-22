import argparse
import re
import sys

import requests


def get_csrf(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return match.group(1) if match else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    session = requests.Session()
    failures = []

    def check(label, response, expected=(200,)):
        if response.status_code not in expected:
            failures.append(f"{label}: HTTP {response.status_code} {response.text[:200]}")
        else:
            print(f"PASS: {label}")

    login_page = session.get(base + "/login", timeout=10)
    check("login page", login_page)
    csrf = get_csrf(login_page.text)
    if not csrf:
        failures.append("login: CSRF token not found")
    else:
        login = session.post(
            base + "/login",
            data={
                "username": args.username,
                "password": args.password,
                "csrf_token": csrf,
            },
            timeout=10,
            allow_redirects=False,
        )
        check("login", login, (302, 200))

    health = session.get(base + "/api/health", timeout=10)
    check("health", health)

    rooms = session.get(base + "/api/rooms", timeout=10)
    check("rooms", rooms)
    if rooms.status_code == 200:
        print(f"PASS: room count={len(rooms.json())}")

    headers = {"X-CSRF-Token": csrf} if csrf else {}
    start = session.post(base + "/api/simulation/start", headers=headers,
                         json={"speed": 1}, timeout=10)
    check("start simulator", start)

    relay = session.post(base + "/api/rooms/R11/relay", headers=headers,
                         json={"state": "ON", "reason": "Smoke test override"},
                         timeout=10)
    check("relay override", relay)

    settings_response = session.put(
        base + "/api/settings",
        headers=headers,
        json={"tariff_per_kwh": 8.0},
        timeout=10,
    )
    check("settings update", settings_response)

    history = session.get(
        base + "/api/history?room=R01&range=1d&bucket=hour",
        timeout=10,
    )
    check("history", history)

    pdf = session.get(base + "/esg/report.pdf", timeout=20)
    check("ESG PDF", pdf)
    if pdf.status_code == 200:
        print(f"PASS: ESG PDF bytes={len(pdf.content)}")

    assistant = session.post(
        base + "/api/assistant/chat",
        headers=headers,
        json={"question": "What is the current campus energy status?"},
        timeout=30,
    )
    check("assistant chat", assistant)

    if failures:
        print("FAIL:")
        print("\n".join(failures))
        return 1
    print("PASS: smoke test completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
