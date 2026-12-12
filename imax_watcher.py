"""Village Cinemas Ticket Watcher.

Monitors configured movie pages on villagecinemas.gr using headless Chromium
(Playwright) and dispatches push notifications via ntfy when new showtime
dates go live.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
import unicodedata
from zoneinfo import ZoneInfo

import requests
import yaml

DEFAULT_CONFIG_FILE = Path("movies.yaml")
DEFAULT_STATE_FILE = Path("state.json")
DEFAULT_NTFY_SERVER = "https://ntfy.sh"
DEFAULT_LOCALE = "el-GR"
DEFAULT_TIMEZONE = "Europe/Athens"
DEFAULT_FAILURE_ALERT_THRESHOLD = 2
DEFAULT_PAGE_TIMEOUT_MS = 30000
DEFAULT_RENDER_WAIT_MS = 15000
DEFAULT_SETTLE_WAIT_MS = 1500

# Normalized (uppercase, accent-stripped) Greek and English month names/abbreviations.
MONTH_LOOKUP: dict[str, int] = {
    # Greek (abbreviations & full nominative/genitive forms)
    "ΙΑΝ": 1,
    "ΙΑΝΟΥΑΡΙΟΣ": 1,
    "ΙΑΝΟΥΑΡΙΟΥ": 1,
    "ΦΕΒ": 2,
    "ΦΕΒΡ": 2,
    "ΦΕΒΡΟΥΑΡΙΟΣ": 2,
    "ΦΕΒΡΟΥΑΡΙΟΥ": 2,
    "ΜΑΡ": 3,
    "ΜΑΡΤ": 3,
    "ΜΑΡΤΙΟΣ": 3,
    "ΜΑΡΤΙΟΥ": 3,
    "ΑΠΡ": 4,
    "ΑΠΡΙΛ": 4,
    "ΑΠΡΙΛΙΟΣ": 4,
    "ΑΠΡΙΛΙΟΥ": 4,
    "ΜΑΙ": 5,
    "ΜΑΙΟΣ": 5,
    "ΜΑΙΟΥ": 5,
    "ΙΟΥΝ": 6,
    "ΙΟΥΝΙΟΣ": 6,
    "ΙΟΥΝΙΟΥ": 6,
    "ΙΟΥΛ": 7,
    "ΙΟΥΛΙΟΣ": 7,
    "ΙΟΥΛΙΟΥ": 7,
    "ΑΥΓ": 8,
    "ΑΥΓΟΥΣΤΟΣ": 8,
    "ΑΥΓΟΥΣΤΟΥ": 8,
    "ΣΕΠ": 9,
    "ΣΕΠΤ": 9,
    "ΣΕΠΤΕΜΒΡΙΟΣ": 9,
    "ΣΕΠΤΕΜΒΡΙΟΥ": 9,
    "ΟΚΤ": 10,
    "ΟΚΤΩΒΡΙΟΣ": 10,
    "ΟΚΤΩΒΡΙΟΥ": 10,
    "ΝΟΕ": 11,
    "ΝΟΕΜ": 11,
    "ΝΟΕΜΒΡΙΟΣ": 11,
    "ΝΟΕΜΒΡΙΟΥ": 11,
    "ΔΕΚ": 12,
    "ΔΕΚΕΜΒΡΙΟΣ": 12,
    "ΔΕΚΕΜΒΡΙΟΥ": 12,
    # English (for /en/movie/... pages)
    "JAN": 1,
    "JANUARY": 1,
    "FEB": 2,
    "FEBRUARY": 2,
    "MAR": 3,
    "MARCH": 3,
    "APR": 4,
    "APRIL": 4,
    "MAY": 5,
    "JUN": 6,
    "JUNE": 6,
    "JUL": 7,
    "JULY": 7,
    "AUG": 8,
    "AUGUST": 8,
    "SEP": 9,
    "SEPT": 9,
    "SEPTEMBER": 9,
    "OCT": 10,
    "OCTOBER": 10,
    "NOV": 11,
    "NOVEMBER": 11,
    "DEC": 12,
    "DECEMBER": 12,
}

_MONTH_ALTERNATION = "|".join(
    sorted((re.escape(k) for k in MONTH_LOOKUP), key=len, reverse=True)
)
DAY_MONTH_PATTERN = re.compile(rf"\b(\d{{1,2}})\s+({_MONTH_ALTERNATION})\b")
ISO_DATE_PATTERN = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")

WAIT_FOR_DATES_JS = (
    "() => /\\b\\d{1,2}\\s*(?:"
    "ΙΑΝ|ΦΕΒ|ΜΑΡ|ΑΠΡ|ΜΑ[ΪΙ]|ΙΟΥΝ|ΙΟΥΛ|ΑΥΓ|ΣΕΠΤ?|ΟΚΤ|ΝΟΕ|ΔΕΚ|"
    "JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEPT?|OCT|NOV|DEC"
    ")\\b/i.test(document.body ? document.body.innerText : '')"
)

BLOCK_PAGE_MARKERS = (
    "just a moment",
    "attention required",
    "access denied",
    "enable javascript and cookies to continue",
    "checking your browser",
)


@dataclass(frozen=True)
class WatcherSettings:
    failure_alert_threshold: int = DEFAULT_FAILURE_ALERT_THRESHOLD
    ntfy_server: str = DEFAULT_NTFY_SERVER
    locale: str = DEFAULT_LOCALE
    timezone: str = DEFAULT_TIMEZONE
    page_timeout_ms: int = DEFAULT_PAGE_TIMEOUT_MS
    render_wait_ms: int = DEFAULT_RENDER_WAIT_MS
    settle_wait_ms: int = DEFAULT_SETTLE_WAIT_MS


@dataclass(frozen=True)
class MovieConfig:
    name: str
    url: str
    cutoff_date: date | None = None
    enabled: bool = True
    allow_empty_dates: bool = True


@dataclass(frozen=True)
class WatcherConfig:
    settings: WatcherSettings
    movies: list[MovieConfig]


def normalize_text(text: str) -> str:
    """Uppercases text and strips combining accents/diacritics (e.g. Greek tonos/dialytika)."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.upper()


def _parse_cutoff_date(value: Any, movie_name: str) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError(
                f"Invalid cutoff_date '{value}' for movie '{movie_name}': "
                "expected YYYY-MM-DD or null."
            ) from exc
    raise ValueError(
        f"Invalid cutoff_date type for movie '{movie_name}': expected YYYY-MM-DD or null."
    )


def load_config(config_path: Path) -> WatcherConfig:
    """Loads and validates watcher settings and movie definitions from YAML or JSON."""
    if not config_path.exists():
        raise FileNotFoundError(
            f"Configuration file not found: {config_path}. "
            "Create movies.yaml or pass --config <path>."
        )

    raw_text = config_path.read_text(encoding="utf-8")
    if config_path.suffix.lower() == ".json":
        raw_data = json.loads(raw_text)
    else:
        raw_data = yaml.safe_load(raw_text)

    if not isinstance(raw_data, dict):
        raise ValueError(f"Config file {config_path} must contain a top-level mapping.")

    raw_settings = raw_data.get("settings") or {}
    if not isinstance(raw_settings, dict):
        raise ValueError("'settings' in config must be a mapping.")

    threshold = int(
        raw_settings.get("failure_alert_threshold", DEFAULT_FAILURE_ALERT_THRESHOLD)
    )
    if threshold < 1:
        raise ValueError("'settings.failure_alert_threshold' must be >= 1.")

    ntfy_server = str(raw_settings.get("ntfy_server", DEFAULT_NTFY_SERVER)).strip()
    if not ntfy_server.startswith(("http://", "https://")):
        raise ValueError("'settings.ntfy_server' must start with http:// or https://.")

    settings = WatcherSettings(
        failure_alert_threshold=threshold,
        ntfy_server=ntfy_server.rstrip("/"),
        locale=str(raw_settings.get("locale", DEFAULT_LOCALE)).strip() or DEFAULT_LOCALE,
        timezone=str(raw_settings.get("timezone", DEFAULT_TIMEZONE)).strip()
        or DEFAULT_TIMEZONE,
        page_timeout_ms=int(raw_settings.get("page_timeout_ms", DEFAULT_PAGE_TIMEOUT_MS)),
        render_wait_ms=int(raw_settings.get("render_wait_ms", DEFAULT_RENDER_WAIT_MS)),
        settle_wait_ms=int(raw_settings.get("settle_wait_ms", DEFAULT_SETTLE_WAIT_MS)),
    )

    raw_movies = raw_data.get("movies")
    if raw_movies is None:
        raw_movies = []
    if not isinstance(raw_movies, list):
        raise ValueError("'movies' in config must be a list.")

    movies: list[MovieConfig] = []
    seen_names: set[str] = set()
    for idx, entry in enumerate(raw_movies):
        if not isinstance(entry, dict):
            raise ValueError(f"Movie entry #{idx + 1} must be a mapping.")

        name = str(entry.get("name", "")).strip()
        url = str(entry.get("url", "")).strip()
        if not name:
            raise ValueError(f"Movie entry #{idx + 1} is missing a non-empty 'name'.")
        if name in seen_names:
            raise ValueError(f"Duplicate movie name '{name}' in config.")
        seen_names.add(name)

        if not url.startswith(("http://", "https://")):
            raise ValueError(
                f"Movie '{name}' has an invalid 'url' ('{url}'): "
                "must start with http:// or https://."
            )

        cutoff = _parse_cutoff_date(entry.get("cutoff_date"), name)
        enabled = bool(entry.get("enabled", True))
        raw_allow_empty = entry.get("allow_empty_dates")
        if raw_allow_empty is None:
            allow_empty = cutoff is None
        else:
            allow_empty = bool(raw_allow_empty)

        movies.append(
            MovieConfig(
                name=name,
                url=url,
                cutoff_date=cutoff,
                enabled=enabled,
                allow_empty_dates=allow_empty,
            )
        )

    return WatcherConfig(settings=settings, movies=movies)


def load_state(state_path: Path) -> dict[str, Any]:
    if state_path.exists():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("movies", {})
                return data
        except json.JSONDecodeError:
            pass
    return {"movies": {}}


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def send_ntfy(
    topic: str,
    title: str,
    message: str,
    *,
    server: str = DEFAULT_NTFY_SERVER,
    token: str | None = None,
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
    if token:
        headers["Authorization"] = f"Bearer {token}"

    resp = requests.post(
        f"{server.rstrip('/')}/{topic}",
        data=message.encode("utf-8"),
        headers=headers,
        timeout=15,
    )
    resp.raise_for_status()


def resolve_yearless_date(
    month: int,
    day: int,
    today: date,
    past_grace_days: int = 14,
) -> date | None:
    """Resolves a (month, day) without a year into the most likely upcoming/recent date.

    Checks candidate years around ``today`` and returns the earliest valid date
    within ``[today - past_grace_days, today + 366 - past_grace_days]``.
    Handles year boundaries (e.g. December -> January) and leap days (Feb 29).
    """
    window_start = today - timedelta(days=past_grace_days)
    window_end = today + timedelta(days=366 - past_grace_days)

    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if window_start <= candidate <= window_end:
            return candidate
    return None


def parse_rendered_dates(
    visible_text: str,
    page_html: str,
    today: date | None = None,
) -> list[str]:
    """Parses showtime dates from the rendered schedule strip and page DOM."""
    ref_today = today or date.today()
    matches: set[str] = set()

    # 1. Rendered Greek or English calendar cards (e.g. "24\nΔΕΚ", "2 ΙΑΝ", "15 MAY")
    normalized_text = normalize_text(visible_text)
    for day_str, mon_str in DAY_MONTH_PATTERN.findall(normalized_text):
        month = MONTH_LOOKUP[mon_str]
        resolved = resolve_yearless_date(month, int(day_str), ref_today)
        if resolved is not None:
            matches.add(resolved.isoformat())

    # 2. ISO dates embedded in rendered DOM attributes/state (e.g. 2026-12-24)
    min_iso_date = ref_today - timedelta(days=30)
    max_iso_date = ref_today + timedelta(days=550)
    for year_str, month_str, day_str in ISO_DATE_PATTERN.findall(page_html):
        try:
            parsed = date(int(year_str), int(month_str), int(day_str))
        except ValueError:
            continue
        if min_iso_date <= parsed <= max_iso_date:
            matches.add(parsed.isoformat())

    return sorted(matches)


def looks_like_block_page(visible_text: str, page_title: str = "") -> bool:
    """Heuristic check for anti-bot / WAF interstitial pages."""
    combined = f"{page_title}\n{visible_text}".lower()
    if len(visible_text.strip()) < 80:
        return True
    return any(marker in combined for marker in BLOCK_PAGE_MARKERS)


def select_new_dates(
    all_dates: list[str],
    cutoff_date: date | None,
    already_notified: set[str],
) -> list[str]:
    """Filters discovered dates by optional cutoff_date and prior notification history."""
    if cutoff_date is not None:
        cutoff_iso = cutoff_date.isoformat()
        candidates = [d for d in all_dates if d > cutoff_iso]
    else:
        candidates = list(all_dates)
    return [d for d in candidates if d not in already_notified]


def build_alert_message(movie: MovieConfig, brand_new_dates: list[str]) -> str:
    joined = ", ".join(brand_new_dates)
    if movie.cutoff_date is not None:
        return (
            f"New dates live after {movie.cutoff_date.isoformat()}: {joined}\n"
            f"{movie.url}"
        )
    return f"Tickets are live! Dates: {joined}\n{movie.url}"


def handle_failure(
    movie: MovieConfig,
    m_state: dict[str, Any],
    reason: str,
    ts: str,
    *,
    threshold: int,
    ntfy_topic: str | None,
    ntfy_server: str,
    ntfy_token: str | None,
    dry_run: bool,
) -> None:
    m_state["consecutive_failures"] = m_state.get("consecutive_failures", 0) + 1
    count = m_state["consecutive_failures"]
    print(f"[{ts}] {movie.name} WARNING ({count}x): {reason}")

    if count >= threshold and not m_state.get("failure_alert_sent", False):
        if dry_run or not ntfy_topic:
            print(
                f"[{ts}] {movie.name} [dry-run] Would send warning alert "
                f"after {count} consecutive failures."
            )
            return
        try:
            send_ntfy(
                topic=ntfy_topic,
                title=f"Watcher Warning: {movie.name}",
                message=f"Failed {count} times in a row ({reason}).\n{movie.url}",
                server=ntfy_server,
                token=ntfy_token,
                priority="default",
                tags="warning",
                click_url=movie.url,
            )
            m_state["failure_alert_sent"] = True
        except Exception as exc:
            print(f"[{ts}] {movie.name} WARNING alert failed to send: {exc}")


def get_current_time(timezone_name: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(timezone_name))
    except Exception:
        return datetime.now()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Watch Village Cinemas movie pages for newly released showtime dates."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_FILE,
        help="Path to YAML or JSON movie configuration file (default: movies.yaml).",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=DEFAULT_STATE_FILE,
        help="Path to persistent state JSON file (default: state.json).",
    )
    parser.add_argument(
        "--ntfy-topic",
        default=None,
        help="Override NTFY_TOPIC environment variable.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scrape and print results without sending notifications or modifying state.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config(args.config)
    settings = config.settings

    enabled_movies = [m for m in config.movies if m.enabled]
    now = get_current_time(settings.timezone)
    ts = now.strftime("%Y-%m-%d %H:%M:%S")

    if not enabled_movies:
        print(
            f"[{ts}] No enabled movies configured in {args.config}. "
            "Add a movie with 'enabled: true' to start watching."
        )
        return 0

    ntfy_topic = (args.ntfy_topic or os.environ.get("NTFY_TOPIC", "")).strip() or None
    ntfy_server = (
        os.environ.get("NTFY_SERVER", "").strip() or settings.ntfy_server
    ).rstrip("/")
    ntfy_token = os.environ.get("NTFY_TOKEN", "").strip() or None

    if not args.dry_run and not ntfy_topic:
        print(
            "Error: NTFY_TOPIC environment variable (or --ntfy-topic) is required "
            "unless running with --dry-run.",
            file=sys.stderr,
        )
        return 1

    # Import Playwright lazily so config/unit tests can import this module without Chromium.
    from playwright.sync_api import (
        TimeoutError as PlaywrightTimeoutError,
        sync_playwright,
    )

    state = load_state(args.state)
    movies_state = state.setdefault("movies", {})
    today = now.date()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale=settings.locale,
            timezone_id=settings.timezone,
            viewport={"width": 1366, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()

        for movie in enabled_movies:
            m_state = movies_state.setdefault(
                movie.name,
                {
                    "notified_dates": [],
                    "consecutive_failures": 0,
                    "failure_alert_sent": False,
                },
            )

            try:
                resp = page.goto(
                    movie.url,
                    wait_until="domcontentloaded",
                    timeout=settings.page_timeout_ms,
                )
                if resp and resp.status >= 400:
                    handle_failure(
                        movie,
                        m_state,
                        f"HTTP {resp.status}",
                        ts,
                        threshold=settings.failure_alert_threshold,
                        ntfy_topic=ntfy_topic,
                        ntfy_server=ntfy_server,
                        ntfy_token=ntfy_token,
                        dry_run=args.dry_run,
                    )
                    continue

                # Dismiss cookie banner if it overlays the schedule
                for label in ("Αποδοχή", "Συμφωνώ", "Accept"):
                    btn = page.locator(f"button:has-text('{label}')").first
                    if btn.count() > 0 and btn.is_visible():
                        btn.click(timeout=2000)
                        break

                # Wait for JS-rendered schedule date strip to appear
                try:
                    page.wait_for_function(
                        WAIT_FOR_DATES_JS,
                        timeout=settings.render_wait_ms,
                    )
                except PlaywrightTimeoutError:
                    pass

                # Small buffer for any remaining XHR responses to settle
                page.wait_for_timeout(settings.settle_wait_ms)

                visible_text = page.inner_text("body")
                page_html = page.content()
                page_title = page.title()
                all_dates = parse_rendered_dates(visible_text, page_html, today=today)

                if not all_dates:
                    if movie.allow_empty_dates and not looks_like_block_page(
                        visible_text, page_title
                    ):
                        m_state["consecutive_failures"] = 0
                        m_state["failure_alert_sent"] = False
                        print(
                            f"[{ts}] {movie.name}: Waiting for tickets "
                            "(0 dates listed yet)"
                        )
                    else:
                        handle_failure(
                            movie,
                            m_state,
                            "0 dates found after JS render "
                            "(possible WAF block or layout change)",
                            ts,
                            threshold=settings.failure_alert_threshold,
                            ntfy_topic=ntfy_topic,
                            ntfy_server=ntfy_server,
                            ntfy_token=ntfy_token,
                            dry_run=args.dry_run,
                        )
                    continue

                m_state["consecutive_failures"] = 0
                m_state["failure_alert_sent"] = False

                already_notified = set(m_state.get("notified_dates", []))
                brand_new_dates = select_new_dates(
                    all_dates, movie.cutoff_date, already_notified
                )

                if brand_new_dates:
                    message = build_alert_message(movie, brand_new_dates)
                    if args.dry_run:
                        print(
                            f"[{ts}] {movie.name} [dry-run] NEW DATES: "
                            f"{brand_new_dates} -> Would send alert:\n{message}"
                        )
                    else:
                        print(
                            f"[{ts}] {movie.name} NEW DATES: "
                            f"{brand_new_dates} -> Sending alert!"
                        )
                        send_ntfy(
                            topic=ntfy_topic,  # type: ignore[arg-type]
                            title=f"{movie.name} Tickets Live",
                            message=message,
                            server=ntfy_server,
                            token=ntfy_token,
                            priority="high",
                            tags="ticket,clapper",
                            click_url=movie.url,
                        )
                        m_state["notified_dates"] = sorted(
                            already_notified | set(brand_new_dates)
                        )
                else:
                    print(
                        f"[{ts}] {movie.name}: OK (parsed={all_dates}, "
                        f"already_notified={sorted(already_notified)})"
                    )

            except Exception as exc:
                handle_failure(
                    movie,
                    m_state,
                    f"Error: {exc}",
                    ts,
                    threshold=settings.failure_alert_threshold,
                    ntfy_topic=ntfy_topic,
                    ntfy_server=ntfy_server,
                    ntfy_token=ntfy_token,
                    dry_run=args.dry_run,
                )

        browser.close()

    if not args.dry_run:
        save_state(args.state, state)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
