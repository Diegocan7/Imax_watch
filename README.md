# Village Cinemas Ticket Watcher

Automated Python monitor that checks [Village Cinemas](https://www.villagecinemas.gr) movie pages every 15 minutes via GitHub Actions and sends instant push notifications to your phone through [ntfy.sh](https://ntfy.sh) when new showtime dates go live past a configured cutoff date.

Currently configured to watch:
- **Dune: Part Three** (dates after `2026-12-23`)
- **Avengers: Doomsday** (dates after `2026-12-23`)

---

## How It Works

1. **Page Polling:** Village Cinemas embeds movie schedules directly into each film's HTML page. `imax_watcher.py` fetches each configured movie URL and scans both inline JSON/attributes (`YYYY-MM-DD`) and rendered calendar labels (`DD/MM`, `ΔΕΚ`, `ΙΑΝ`).
2. **Cutoff Filtering:** Any valid date strictly after the movie's `cutoff_date` triggers a notification.
3. **Instant Push Alerts:** Alerts are dispatched via HTTP `POST` to `https://ntfy.sh/<NTFY_TOPIC>` with high priority.
4. **Serverless Scheduling:** `.github/workflows/imax_watcher.yml` runs the script on a `*/15 * * * *` cron schedule (at `:00`, `:15`, `:30`, and `:45` past every hour, subject to normal GitHub Actions queue latency) so your computer does not need to stay on.

---

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       └── imax_watcher.yml   # Scheduled GitHub Actions workflow
├── imax_watcher.py            # Scraper & ntfy notification script
└── README.md
```

---

## Setup

### 1. Subscribe on Your Phone
1. Install the **ntfy** app on iOS or Android.
2. Tap **+** and subscribe to a unique, private topic name (e.g., `athens-imax-alerts-9482`).
3. Make sure notifications are allowed and set to **Immediate Delivery** in your phone's settings.

### 2. Configure GitHub Secrets
1. Go to your repository's **Settings → Secrets and variables → Actions**.
2. Click **New repository secret**:
   - **Name:** `NTFY_TOPIC`
   - **Value:** Your private ntfy topic name

### 3. Verify the Workflow
1. Open the **Actions** tab in your repository.
2. Select **Village Cinemas IMAX Watcher** and click **Run workflow** to trigger a manual test run.

---

## Configuration

Edit the `MOVIES` list in `imax_watcher.py` to add, remove, or update monitored films and cutoff dates:

```python
MOVIES = [
    {
        "name": "Dune: Part Three",
        "url": "[https://www.villagecinemas.gr/el/movie/dune-meros-trito-dune-part-three](https://www.villagecinemas.gr/el/movie/dune-meros-trito-dune-part-three)",
        "cutoff_date": date(2026, 12, 23),
    },
    {
        "name": "Avengers: Doomsday",
        "url": "[https://www.villagecinemas.gr/el/movie/ekdikites-i-anodos-tou-doctor-doom-avengers-doomsday](https://www.villagecinemas.gr/el/movie/ekdikites-i-anodos-tou-doctor-doom-avengers-doomsday)",
        "cutoff_date": date(2026, 12, 23),
    },
]
```

> **Tip:** To test push delivery end-to-end, temporarily lower a movie's `cutoff_date` to a date already listed on the site, trigger a manual workflow run, and then restore the original cutoff date.

---

## Local Execution

```bash
pip install requests
export NTFY_TOPIC="your-private-topic"   # On Windows PowerShell: $env:NTFY_TOPIC="your-private-topic"
python imax_watcher.py
```

---

## Stopping Alerts After Booking

Because each scheduled run is stateless, the script will continue sending alerts every 15 minutes once new dates appear:
- **Booked one movie:** Remove its entry from `MOVIES` in `imax_watcher.py` and push the change.
- **Booked all movies:** Go to **Actions → Village Cinemas IMAX Watcher → `...` (top right) → Disable workflow**.
