import json
import os
import re
from datetime import date, datetime
from pathlib import Path
import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

NTFY_TOPIC = os.environ["NTFY_TOPIC"].strip()
STATE_FILE = Path("state.json")
FAILURE_ALERT_THRESHOLD = 2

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

GREEK_MONTHS = {
    "ΙΑΝ": (2027, 1),
    "ΦΕΒ": (2027, 2),
    "ΔΕΚ": (2026, 12),
}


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

    resp = requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers=headers,
        timeout=15,
    )
    resp.raise_for_status()


def parse_rendered_dates(visible_text: str, page_html: str) -> list[str]:
    """Parses all dates from the JavaScript-rendered schedule strip and DOM."""
    matches = set()

    # 1. Rendered Greek calendar cards (e.g. "24\nΔΕΚ" or "24 ΔΕΚ", "2 ΙΑΝ")
    for day_str, mon_str in re.findall(r"\b(\d{1,2})\s+(ΔΕΚ|ΙΑΝ|ΦΕΒ)\b", visible_text):
        year, month = GREEK_MONTHS[mon_str]
        try:
            matches.add(date(year, month, int(day_str)).isoformat())
        except ValueError:
            pass

    # 2. ISO dates injected into rendered DOM attributes/state (e.g. 2026-12-24)
    for y, m, d in re.findall(r"\b(202[6-7])-(\d{2})-(\d{2})\b", page_html):
        try:
            matches.add(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            pass

    return sorted(matches)


def handle_failure(
    movie_name: str, movie_url: str, m_state: dict, reason: str, ts: str
) -> None:
    m_state["consecutive_failures"] = m_state.get("consecutive_failures", 0) + 1
    count = m_state["consecutive_failures"]
    print(f"[{ts}] {movie_name} WARNING ({count}x): {reason}")

    if count >= FAILURE_ALERT_THRESHOLD and not m_state.get("failure_alert_sent", False):
        try:
            send_ntfy(
                title=f"Watcher Warning: {movie_name}",
                message=f"Failed {count} times in a row ({reason}).\n{movie_url}",
                priority="default",
                tags="warning",
                click_url=movie_url,
            )
            m_state["failure_alert_sent"] = True
        except Exception as exc:
            print(f"[{ts}] {movie_name} WARNING alert failed to send: {exc}")


def main() -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    state = load_state()
    movies_state = state.setdefault("movies", {})

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale="el-GR",
            timezone_id="Europe/Athens",
            viewport={"width": 1366, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()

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
                resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                if resp and resp.status >= 400:
                    handle_failure(name, url, m_state, f"HTTP {resp.status}", ts)
                    continue

                # Dismiss cookie banner if it overlays the schedule
                for label in ("Αποδοχή", "Συμφωνώ", "Accept"):
                    btn = page.locator(f"button:has-text('{label}')").first
                    if btn.count() > 0 and btn.is_visible():
                        btn.click(timeout=2000)
                        break

                # Wait for the JS-rendered Greek month strip ("ΔΕΚ" or "ΙΑΝ") to appear
                try:
                    page.wait_for_function(
                        "() => /\\b\\d{1,2}\\s*(ΔΕΚ|ΙΑΝ)\\b/.test(document.body.innerText)",
                        timeout=15000,
                    )
                except PlaywrightTimeoutError:
                    pass

                # Small buffer for any remaining XHR responses to settle
                page.wait_for_timeout(1500)

                visible_text = page.inner_text("body")
                page_html = page.content()
                all_dates = parse_rendered_dates(visible_text, page_html)

                if not all_dates:
                    handle_failure(
                        name,
                        url,
                        m_state,
                        "0 dates found after JS render (possible WAF block or layout change)",
                        ts,
                    )
                    continue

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
                            f"New dates live after {cutoff_iso}: "
                            f"{', '.join(brand_new_dates)}\n{url}"
                        ),
                        priority="high",
                        tags="ticket,clapper",
                        click_url=url,
                    )
                    m_state["notified_dates"] = sorted(
                        already_notified | set(brand_new_dates)
                    )
                else:
                    print(
                        f"[{ts}] {name}: OK (parsed={all_dates}, "
                        f"already_notified={sorted(already_notified)})"
                    )

            except Exception as exc:
                handle_failure(name, url, m_state, f"Error: {exc}", ts)

        browser.close()

    save_state(state)


if __name__ == "__main__":
    main()
