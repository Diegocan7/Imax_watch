import os
import re
from datetime import date, datetime
import requests

TARGET_URL = "https://www.villagecinemas.gr/en/presales/"
NTFY_TOPIC = os.environ["NTFY_TOPIC"]  # Stored in GitHub Secrets
CUTOFF_DATE = date(2026, 12, 23)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,el;q=0.8",
}


def send_alert(found_dates: list[str]) -> None:
    message = (
        f"New Village Cinemas IMAX dates detected after {CUTOFF_DATE}: "
        f"{', '.join(found_dates)}\n{TARGET_URL}"
    )
    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={
            "Title": "IMAX Tickets Live (The Mall Athens)",
            "Priority": "high",
            "Tags": "ticket,clapper",
        },
        timeout=15,
    )


def find_dates_after_cutoff(text: str) -> list[str]:
    matches = []

    for y, m, d in re.findall(r"\b(202[6-7])-(\d{2})-(\d{2})\b", text):
        try:
            dt = date(int(y), int(m), int(d))
            if dt > CUTOFF_DATE:
                matches.append(dt.isoformat())
        except ValueError:
            pass

    for d, m, y in re.findall(r"\b(\d{2})/(\d{2})(?:/(202[6-7]))?\b", text):
        try:
            year = int(y) if y else 2026
            dt = date(year, int(m), int(d))
            if dt > CUTOFF_DATE:
                matches.append(dt.isoformat())
        except ValueError:
            pass

    return sorted(set(matches))


def main() -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    resp = requests.get(TARGET_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()

    if "imax" in resp.text.lower():
        new_dates = find_dates_after_cutoff(resp.text)
        if new_dates:
            print(f"[{timestamp}] FOUND: {new_dates} -> Sending alert!")
            send_alert(new_dates)
            return

    print(f"[{timestamp}] No dates after {CUTOFF_DATE} yet.")


if __name__ == "__main__":
    main()