import html
import os
import re
from datetime import date, datetime
import requests

TARGET_URL = "https://www.villagecinemas.gr/el/movie/dune-meros-trito-dune-part-three"
NTFY_TOPIC = os.environ["NTFY_TOPIC"]
CUTOFF_DATE = date(2026, 12, 15)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "el-GR,el;q=0.9,en;q=0.8",
}


def send_alert(found_dates: list[str]) -> None:
    message = (
        f"Dune Part Three IMAX dates detected after {CUTOFF_DATE}: "
        f"{', '.join(found_dates)}\n{TARGET_URL}"
    )
    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={
            "Title": "Dune IMAX Tickets Live (Village Cinemas)",
            "Priority": "high",
            "Tags": "ticket,clapper",
        },
        timeout=15,
    )


def find_dates_after_cutoff(raw_html: str) -> list[str]:
    matches = set()

    # Unescape inline JSON strings and create a tag-stripped version for visible labels
    unescaped = html.unescape(raw_html).replace('\\"', '"')
    plain_text = re.sub(r"<[^>]+>", " ", unescaped)

    # 1. ISO dates in inline JSON/attributes (e.g., 2026-12-24 or 2027-01-02)
    for y, m, d in re.findall(r"\b(202[6-7])-(\d{2})-(\d{2})\b", unescaped):
        try:
            dt = date(int(y), int(m), int(d))
            if dt > CUTOFF_DATE:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    # 2. Slash dates for Dec 2026 or Jan 2027 (e.g., 24/12 or 24/12/2026)
    for d in re.findall(r"\b(\d{1,2})/12(?:/2026)?\b", plain_text):
        try:
            dt = date(2026, 12, int(d))
            if dt > CUTOFF_DATE:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    for d in re.findall(r"\b(\d{1,2})/01/2027\b", plain_text):
        try:
            dt = date(2027, 1, int(d))
            if dt > CUTOFF_DATE:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    # 3. Greek calendar labels on the page (e.g., "24 ΔΕΚ" or "2 ΙΑΝ")
    for d in re.findall(r"\b(\d{1,2})\s*ΔΕΚ\b", plain_text):
        try:
            dt = date(2026, 12, int(d))
            if dt > CUTOFF_DATE:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    for d in re.findall(r"\b(\d{1,2})\s*ΙΑΝ\b", plain_text):
        try:
            dt = date(2027, 1, int(d))
            if dt > CUTOFF_DATE:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    return sorted(matches)


def main() -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    resp = requests.get(TARGET_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()

    new_dates = find_dates_after_cutoff(resp.text)
    if new_dates:
        print(f"[{timestamp}] FOUND: {new_dates} -> Sending alert!")
        send_alert(new_dates)
    else:
        print(f"[{timestamp}] No dates after {CUTOFF_DATE} yet.")


if __name__ == "__main__":
    main()
