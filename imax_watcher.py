import html
import json
import os
import re
from datetime import date, datetime
from pathlib import Path
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

NTFY_TOPIC = os.environ["NTFY_TOPIC"]
STATE_FILE = Path("state.json")
FAILURE_ALERT_THRESHOLD = 2  # Alert after 2 consecutive failures to ignore transient blips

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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "el-GR,el;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.villagecinemas.gr/el/",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
}


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    retry = Retry(
        total=3,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"movies": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def send_ntfy(
    title: str,
    message: str,
    priority: str = "high",
    tags: str = "ticket,clapper",
    click_url: str | None = None,
) -> None:
    headers = {
        "Title": title,
        "Priority": priority,
        "Tags": tags,
    }
    if click_url:
        headers["Click"] = click_url

    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers=headers,
        timeout=15,
    )


def extract_all_dates(raw_html: str) -> list[str]:
    """Extracts all valid YYYY-MM-DD dates found on the movie page."""
    matches = set()

    unescaped = html.unescape(raw_html).replace('\\"', '"')
    plain_text = re.sub(r"<[^>]+>", " ", unescaped)

    # 1. ISO dates in inline JSON/attributes (e.g., 2026-12-24 or 2027-01-02)
    for y, m, d in re.findall(r"\b(202[6-7])-(\d{2})-(\d{2})\b", unescaped):
        try:
            matches.add(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            pass

    # 2. Slash dates for Dec 2026 or Jan 2027 (e.g., 24/12 or 24/12/2026)
    for d in re.findall(r"\b(\d{1,2})/12(?:/2026)?\b", plain_text):
        try:
            matches.add(date(2026, 12, int(d)).isoformat())
        except ValueError:
            pass

    for d in re.findall(r"\b(\d{1,2})/01/2027\b", plain_text):
        try:
            matches.add(date(2027, 1, int(d)).isoformat())
        except ValueError:
            pass

    # 3. Greek calendar labels on the page (e.g., "24 ΔΕΚ" or "2 ΙΑΝ")
    for d in re.findall(r"\b(\d{1,2})\s*ΔΕΚ\b", plain_text):
        try:
            matches.add(date(2026, 12, int(d)).isoformat())
        except ValueError:
            pass

    for d in re.findall(r"\b(\d{1,2})\s*ΙΑΝ\b", plain_text):
        try:
            matches.add(date(2027, 1, int(d)).isoformat())
        except ValueError:
            pass

    return sorted(matches)


def handle_failure(movie_name: str, movie_url: str, m_state: dict, reason: str, ts: str) -> None:
    m_state["consecutive_failures"] = m_state.get("consecutive_failures", 0) + 1
    count = m_state["consecutive_failures"]
    print(f"[{ts}] {movie_name} WARNING ({count}x): {reason}")

    if count >= FAILURE_ALERT_THRESHOLD and not m_state.get("failure_alert_sent", False):
        send_ntfy(
            title=f"Watcher Warning: {movie_name}",
            message=(
                f"Failed {count} times in a row ({reason}). "
                f"Village Cinemas may be blocking requests or changed its page layout.\n{movie_url}"
            ),
            priority="default",
            tags="warning",
            click_url=movie_url,
        )
        m_state["failure_alert_sent"] = True


def main() -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    session = build_session()
    state = load_state()
    movies_state = state.setdefault("movies", {})

    for movie in MOVIES:
        name = movie["name"]
        url = movie["url"]
        cutoff_iso = movie["cutoff_date"].isoformat()

        m_state = movies_state.setdefault(
            name,
            {
                "notified_dates": [],
                "consecutive_failures": 0,
                "failure_alert_sent": False,
            },
        )

        try:
            resp = session.get(url, timeout=20)
            if resp.status_code != 200:
                handle_failure(name, url, m_state, f"HTTP {resp.status_code}", ts)
                continue

            all_dates = extract_all_dates(resp.text)

            # Sanity check: a live movie page should always contain at least its current dates.
            # Zero dates usually means a WAF/CAPTCHA challenge page or an HTML structure change.
            if not all_dates:
                handle_failure(
                    name,
                    url,
                    m_state,
                    "0 dates parsed (possible WAF block or HTML change)",
                    ts,
                )
                continue

            # Healthy response: clear any prior failure state
            m_state["consecutive_failures"] = 0
            m_state["failure_alert_sent"] = False

            target_dates = [d for d in all_dates if d > cutoff_iso]
            already_notified = set(m_state.get("notified_dates", []))
            brand_new_dates = [d for d in target_dates if d not in already_notified]

            if brand_new_dates:
                print(f"[{ts}] {name} NEW DATES: {brand_new_dates} -> Sending alert!")
                send_ntfy(
                    title=f"{name} Tickets Live",
                    message=(
                        f"New dates released after {cutoff_iso}: "
                        f"{', '.join(brand_new_dates)}\n{url}"
                    ),
                    priority="high",
                    tags="ticket,clapper",
                    click_url=url,
                )
                m_state["notified_dates"] = sorted(already_notified | set(brand_new_dates))
            else:
                print(
                    f"[{ts}] {name}: OK (no unnotified dates after {cutoff_iso}; "
                    f"already notified: {sorted(already_notified)})"
                )

        except requests.RequestException as exc:
            handle_failure(name, url, m_state, f"Network error: {exc}", ts)

    save_state(state)


if __name__ == "__main__":
    main()
