# Village Cinemas Ticket Watcher

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/Diegocan7/Imax_watch/actions/workflows/ci.yml/badge.svg)](https://github.com/Diegocan7/Imax_watch/actions/workflows/ci.yml)

Automated, serverless Python monitor that watches any movie page on [Village Cinemas](https://www.villagecinemas.gr) using Playwright and GitHub Actions, and sends instant push notifications to your phone via [ntfy](https://ntfy.sh) the moment new showtime dates go live.

---

## Features

- **Watch Any Movie:** Configure any number of movies in `movies.yaml` (or a JSON config file) without touching Python code.
- **Year-Round Greek & English Date Parsing:** Supports all 12 Greek and English month names/abbreviations with automatic year rollover (e.g., December to January) and DOM ISO date extraction.
- **Flexible Alert Modes:** Notify as soon as **any** date appears for an upcoming release, or only for dates strictly **after** a `cutoff_date`.
- **Stateful Deduplication:** Persists notified dates in `state.json` so you only get alerted once per newly released date.
- **Failure Warnings:** Sends a warning alert if scraping fails repeatedly (e.g., layout change or site block).
- **Dry-Run Support:** Preview what the watcher detects locally or from GitHub Actions without sending push notifications or mutating `state.json`.

---

## Quick Start (Fork & Deploy in 3 Minutes)

### 1. Fork This Repository
Click **Fork** at the top right of this repository so you have your own copy to configure and run on GitHub Actions.

### 2. Subscribe to Notifications on Your Phone
1. Install the **ntfy** app on iOS or Android (or use the [ntfy web app](https://ntfy.sh/app)).
2. Tap **+** and subscribe to a unique, hard-to-guess topic name (e.g., `my-cinema-alerts-9482`).
   > Treat your topic name like a password — anyone who knows it on `ntfy.sh` can subscribe or publish to it.
3. Enable notifications and set them to **Immediate Delivery** in your phone's settings.

### 3. Add Your GitHub Secret
1. In your forked repository, go to **Settings → Secrets and variables → Actions**.
2. Click **New repository secret**:
   - **Name:** `NTFY_TOPIC`
   - **Value:** Your private ntfy topic name
3. *(Optional)* If you use a self-hosted or authenticated ntfy server, you can also add `NTFY_SERVER` and `NTFY_TOKEN` secrets.

### 4. Add the Movies You Want to Watch
1. Open [villagecinemas.gr](https://www.villagecinemas.gr), navigate to the movie you want to track, and copy its URL (e.g., `https://www.villagecinemas.gr/el/movie/...` or `/en/movie/...`).
2. Edit `movies.yaml` and add your movie with `enabled: true`:

```yaml
settings:
  failure_alert_threshold: 2
  ntfy_server: "https://ntfy.sh"
  locale: "el-GR"
  timezone: "Europe/Athens"

movies:
  # Alert as soon as ANY showtime date goes live:
  - name: "Upcoming Blockbuster"
    url: "https://www.villagecinemas.gr/el/movie/upcoming-blockbuster"
    cutoff_date: null
    enabled: true

  # Or alert only when dates AFTER a specific cutoff go live:
  - name: "Already Partially On Sale"
    url: "https://www.villagecinemas.gr/el/movie/some-other-movie"
    cutoff_date: "2026-12-23"
    enabled: true
```

### 5. Test with a Dry Run
1. Go to the **Actions** tab in your fork.
2. Select **Village Cinemas Ticket Watcher** → **Run workflow**.
3. Check **Dry run** and click **Run workflow** to inspect the logs without sending notifications.
4. Once it looks right, run it again with **Dry run** unchecked to verify live delivery.

### 6. Enable Automatic Polling
The scheduled cron trigger is commented out by default so newly forked repositories don't run unnecessarily before configuration.

To run automatically every 15 minutes, open `.github/workflows/imax_watcher.yml` and uncomment the `schedule` block:

```yaml
on:
  schedule:
    - cron: "*/15 * * * *"
  workflow_dispatch:
```

> **Note:** GitHub Actions cron jobs are subject to normal queue latency (typically a few minutes). Please avoid overly aggressive polling intervals.

---

## Configuration Reference (`movies.yaml`)

| Field | Required | Default | Description |
| --- | --- | --- | --- |
| `name` | Yes | — | Unique display name used in notifications and `state.json`. |
| `url` | Yes | — | Full Village Cinemas movie page URL (`http://` or `https://`). |
| `cutoff_date` | No | `null` | `YYYY-MM-DD`. Only dates strictly **after** this date trigger an alert. Leave `null` (or omit) to alert on any showtime date. |
| `enabled` | No | `true` | Set to `false` to pause watching a movie without deleting its entry. |
| `allow_empty_dates` | No | `true` if `cutoff_date` is `null`, else `false` | Controls whether finding 0 dates counts as "waiting for tickets" or as a scrape failure. |

Top-level `settings` keys (all optional):
- `failure_alert_threshold` (default `2`): Consecutive failures before sending a warning notification.
- `ntfy_server` (default `https://ntfy.sh`): Base URL of your ntfy server (overridden by `NTFY_SERVER` env var).
- `locale` (default `el-GR`) & `timezone` (default `Europe/Athens`): Browser context locale and reference timezone.
- `page_timeout_ms` (`30000`), `render_wait_ms` (`15000`), `settle_wait_ms` (`1500`): Playwright timing thresholds.

JSON configuration files (`.json`) are also supported via `--config movies.json`.

---

## Local Usage & Testing

```bash
pip install -r requirements.txt
playwright install chromium

# Dry-run test (no NTFY_TOPIC required, does not modify state.json)
python3 imax_watcher.py --dry-run

# Live run
export NTFY_TOPIC="your-private-topic"
python3 imax_watcher.py
```

CLI options:
- `--config PATH` — Path to YAML or JSON config file (default: `movies.yaml`)
- `--state PATH` — Path to state file (default: `state.json`)
- `--ntfy-topic TOPIC` — Override `NTFY_TOPIC` environment variable
- `--dry-run` — Scrape and log detected dates without sending alerts or updating `state.json`

Run the unit test suite:

```bash
python3 -m unittest discover -s tests -v
```

---

## Stopping Alerts After Booking

Once a date has been notified, it is recorded in `state.json` and will not notify again for that same date. When you're done watching a film:
- **Pause or remove one movie:** Set `enabled: false` (or remove the entry) in `movies.yaml` and commit.
- **Stop all checks:** Go to **Actions → Village Cinemas Ticket Watcher → `...` → Disable workflow** (or comment out the `schedule` block).

---

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       ├── ci.yml                # Unit tests & config validation on push/PR
│       └── imax_watcher.yml      # Ticket watcher workflow (manual + optional cron)
├── tests/
│   └── test_watcher.py           # Unit tests for config loading, date parsing & filtering
├── CONTRIBUTING.md
├── LICENSE
├── README.md
├── imax_watcher.py               # Generalized Playwright watcher & ntfy notifier
├── movies.yaml                   # Movie & watcher configuration
├── requirements.txt
└── state.json                    # Persistent notification & failure state
```

---

## License

Released under the [MIT License](LICENSE).
