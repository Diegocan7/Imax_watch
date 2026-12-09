import html
import os
import re
from datetime import date, datetime
import requests

NTFY_TOPIC = os.environ["NTFY_TOPIC"]

MOVIES = [
    {
        "name": "Dune: Part Three",
        "url": "https://www.villagecinemas.gr/el/movie/dune-meros-trito-dune-part-three",
        "cutoff_date": date(2026, 12, 23),
    },
    {
        "name": "Avengers: Doomsday",
        "url": "https://www.villagecinemas.gr/el/movie/ekdikites-i-anodos-tou-doctor-doom-avengers-doomsday",
        "cutoff_date": date(2026, 12, 23),
    },
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "el-GR,el;q=0.9,en;q=0.8",
}


def send_alert(
    movie_name: str, movie_url: str, cutoff_date: date, found_dates: list[str]
) -> None:
    message = (
        f"{movie_name} dates detected after {cutoff_date}: "
        f"{', '.join(found_dates)}\n{movie_url}"
    )
    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={
            "Title": f"{movie_name} Tickets Live",
            "Priority": "high",
            "Tags": "ticket,clapper",
        },
        timeout=15,
    )


def find_dates_after_cutoff(raw_html: str, cutoff_date: date) -> list[str]:
    matches = set()

    unescaped = html.unescape(raw_html).replace('\\"', '"')
    plain_text = re.sub(r"<[^>]+>", " ", unescaped)

    # 1. ISO dates in inline JSON/attributes (e.g., 2026-12-24 or 2027-01-02)
    for y, m, d in re.findall(r"\b(202[6-7])-(\d{2})-(\d{2})\b", unescaped):
        try:
            dt = date(int(y), int(m), int(d))
            if dt > cutoff_date:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    # 2. Slash dates for Dec 2026 or Jan 2027 (e.g., 24/12 or 24/12/2026)
    for d in re.findall(r"\b(\d{1,2})/12(?:/2026)?\b", plain_text):
        try:
            dt = date(2026, 12, int(d))
            if dt > cutoff_date:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    for d in re.findall(r"\b(\d{1,2})/01/2027\b", plain_text):
        try:
            dt = date(2027, 1, int(d))
            if dt > cutoff_date:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    # 3. Greek calendar labels on the page (e.g., "24 ΔΕΚ" or "2 ΙΑΝ")
    for d in re.findall(r"\b(\d{1,2})\s*ΔΕΚ\b", plain_text):
        try:
            dt = date(2026, 12, int(d))
            if dt > cutoff_date:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    for d in re.findall(r"\b(\d{1,2})\s*ΙΑΝ\b", plain_text):
        try:
            dt = date(2027, 1, int(d))
            if dt > cutoff_date:
                matches.add(dt.isoformat())
        except ValueError:
            pass

    return sorted(matches)


def main() -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for movie in MOVIES:
        try:
            resp = requests.get(movie["url"], headers=HEADERS, timeout=20)
            resp.raise_for_status()

            new_dates = find_dates_after_cutoff(resp.text, movie["cutoff_date"])
            if new_dates:
                print(
                    f"[{timestamp}] {movie['name']} FOUND: {new_dates} -> Sending alert!"
                )
                send_alert(movie["name"], movie["url"], movie["cutoff_date"], new_dates)
            else:
                print(
                    f"[{timestamp}] {movie['name']}: No dates after {movie['cutoff_date']} yet."
                )
        except requests.RequestException as exc:
            print(f"[{timestamp}] {movie['name']} request error: {exc}")


if __name__ == "__main__":
    main()
