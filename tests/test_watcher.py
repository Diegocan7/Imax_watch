from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import imax_watcher as watcher


class TestDateParsing(unittest.TestCase):
    def test_all_twelve_greek_months(self) -> None:
        today = date(2026, 1, 15)
        sample_text = (
            "15 ΙΑΝ  14 ΦΕΒ  25 ΜΆΡ  10 ΑΠΡ  1 ΜΑΪ  21 ΙΟΥΝ  "
            "4 ΙΟΥΛ  15 ΑΥΓ  12 ΣΕΠΤ  28 ΟΚΤ  17 ΝΟΕ  24 ΔΕΚ"
        )
        dates = watcher.parse_rendered_dates(sample_text, "", today=today)
        self.assertEqual(
            dates,
            [
                "2026-01-15",
                "2026-02-14",
                "2026-03-25",
                "2026-04-10",
                "2026-05-01",
                "2026-06-21",
                "2026-07-04",
                "2026-08-15",
                "2026-09-12",
                "2026-10-28",
                "2026-11-17",
                "2026-12-24",
            ],
        )

    def test_english_months(self) -> None:
        today = date(2026, 6, 1)
        sample_text = "18 JUN  02 Jul  15 AUG  05 Sep"
        dates = watcher.parse_rendered_dates(sample_text, "", today=today)
        self.assertEqual(
            dates,
            ["2026-06-18", "2026-07-02", "2026-08-15", "2026-09-05"],
        )

    def test_year_rollover_december_to_january(self) -> None:
        today = date(2026, 12, 12)
        sample_text = "24\nΔΕΚ  02\nΙΑΝ  14 ΦΕΒ"
        dates = watcher.parse_rendered_dates(sample_text, "", today=today)
        self.assertEqual(dates, ["2026-12-24", "2027-01-02", "2027-02-14"])

    def test_year_rollover_early_january_recent_december(self) -> None:
        today = date(2027, 1, 2)
        resolved = watcher.resolve_yearless_date(12, 30, today=today)
        self.assertEqual(resolved, date(2026, 12, 30))

    def test_leap_day_resolution(self) -> None:
        # In December 2027, "29 ΦΕΒ" should resolve to leap year 2028-02-29.
        resolved = watcher.resolve_yearless_date(2, 29, today=date(2027, 12, 15))
        self.assertEqual(resolved, date(2028, 2, 29))

        # No leap year around 2026 -> None
        self.assertIsNone(watcher.resolve_yearless_date(2, 29, today=date(2026, 5, 1)))

    def test_iso_dates_in_html_and_sanity_window(self) -> None:
        today = date(2026, 12, 12)
        html = (
            '<div data-date="2026-12-25"></div>'
            '<div data-date="2027-01-03"></div>'
            '<meta name="published" content="2021-05-01">'
            '<meta name="expires" content="2099-12-31">'
            '<div data-invalid="2026-02-30"></div>'
        )
        dates = watcher.parse_rendered_dates("", html, today=today)
        self.assertEqual(dates, ["2026-12-25", "2027-01-03"])


class TestConfigLoading(unittest.TestCase):
    def test_default_repo_config_is_valid(self) -> None:
        repo_config = Path(__file__).resolve().parent.parent / "movies.yaml"
        cfg = watcher.load_config(repo_config)
        self.assertEqual(cfg.settings.failure_alert_threshold, 2)
        self.assertEqual(cfg.settings.ntfy_server, "https://ntfy.sh")
        self.assertTrue(all(not m.enabled for m in cfg.movies))

    def test_yaml_config_with_unquoted_and_null_cutoff(self) -> None:
        yaml_content = """
settings:
  failure_alert_threshold: 3
  ntfy_server: "https://ntfy.example.com/"
movies:
  - name: "Movie A"
    url: "https://www.villagecinemas.gr/el/movie/a"
    cutoff_date: 2026-12-23
  - name: "Movie B"
    url: "https://www.villagecinemas.gr/el/movie/b"
    cutoff_date: null
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "movies.yaml"
            path.write_text(yaml_content, encoding="utf-8")
            cfg = watcher.load_config(path)

        self.assertEqual(cfg.settings.failure_alert_threshold, 3)
        self.assertEqual(cfg.settings.ntfy_server, "https://ntfy.example.com")
        self.assertEqual(len(cfg.movies), 2)
        self.assertEqual(cfg.movies[0].cutoff_date, date(2026, 12, 23))
        self.assertFalse(cfg.movies[0].allow_empty_dates)
        self.assertIsNone(cfg.movies[1].cutoff_date)
        self.assertTrue(cfg.movies[1].allow_empty_dates)

    def test_json_config_support(self) -> None:
        payload = {
            "movies": [
                {
                    "name": "JSON Film",
                    "url": "https://www.villagecinemas.gr/en/movie/json-film",
                    "cutoff_date": "2027-03-10",
                    "enabled": True,
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "movies.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            cfg = watcher.load_config(path)

        self.assertEqual(len(cfg.movies), 1)
        self.assertEqual(cfg.movies[0].name, "JSON Film")
        self.assertEqual(cfg.movies[0].cutoff_date, date(2027, 3, 10))

    def test_invalid_configs_raise_value_error(self) -> None:
        bad_configs = [
            # Duplicate names
            """
movies:
  - name: "Dup"
    url: "https://www.villagecinemas.gr/el/movie/1"
  - name: "Dup"
    url: "https://www.villagecinemas.gr/el/movie/2"
""",
            # Bad URL
            """
movies:
  - name: "Bad URL"
    url: "ftp://example.com/movie"
""",
            # Bad cutoff date
            """
movies:
  - name: "Bad Date"
    url: "https://www.villagecinemas.gr/el/movie/1"
    cutoff_date: "23-12-2026"
""",
        ]
        for content in bad_configs:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "bad.yaml"
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    watcher.load_config(path)


class TestFilteringAndAlerts(unittest.TestCase):
    def test_select_new_dates_with_and_without_cutoff(self) -> None:
        all_dates = ["2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"]

        # With cutoff: strictly greater than cutoff and not already notified
        self.assertEqual(
            watcher.select_new_dates(
                all_dates,
                cutoff_date=date(2026, 12, 23),
                already_notified={"2026-12-24"},
            ),
            ["2026-12-25"],
        )

        # Without cutoff: any date not yet notified
        self.assertEqual(
            watcher.select_new_dates(
                all_dates,
                cutoff_date=None,
                already_notified={"2026-12-22"},
            ),
            ["2026-12-23", "2026-12-24", "2026-12-25"],
        )

    def test_build_alert_message(self) -> None:
        movie_with_cutoff = watcher.MovieConfig(
            name="Film",
            url="https://www.villagecinemas.gr/el/movie/film",
            cutoff_date=date(2026, 12, 23),
        )
        msg1 = watcher.build_alert_message(movie_with_cutoff, ["2026-12-24"])
        self.assertIn("after 2026-12-23", msg1)
        self.assertIn("2026-12-24", msg1)

        movie_without_cutoff = watcher.MovieConfig(
            name="Film",
            url="https://www.villagecinemas.gr/el/movie/film",
            cutoff_date=None,
        )
        msg2 = watcher.build_alert_message(movie_without_cutoff, ["2026-12-24"])
        self.assertIn("Tickets are live!", msg2)
        self.assertIn("2026-12-24", msg2)

    def test_block_page_detection(self) -> None:
        self.assertTrue(watcher.looks_like_block_page("short"))
        self.assertTrue(
            watcher.looks_like_block_page(
                "Please wait while we check your browser " * 5,
                page_title="Just a moment...",
            )
        )
        self.assertFalse(
            watcher.looks_like_block_page(
                "Village Cinemas Movie Details Coming Soon — synopsis and cast information "
                * 3,
                page_title="Upcoming Film | Village Cinemas",
            )
        )

    @patch("imax_watcher.requests.post")
    def test_send_ntfy_with_custom_server_and_token(
        self, mock_post: MagicMock
    ) -> None:
        mock_resp = MagicMock()
        mock_post.return_value = mock_resp

        watcher.send_ntfy(
            topic="my-topic",
            title="Test Title",
            message="Test Body",
            server="https://ntfy.example.com/",
            token="secret-tok",
            click_url="https://www.villagecinemas.gr",
        )

        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], "https://ntfy.example.com/my-topic")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-tok")
        self.assertEqual(kwargs["headers"]["Click"], "https://www.villagecinemas.gr")
        mock_resp.raise_for_status.assert_called_once()

    @patch("imax_watcher.send_ntfy")
    def test_handle_failure_respects_threshold_and_dry_run(
        self, mock_send: MagicMock
    ) -> None:
        movie = watcher.MovieConfig(
            name="Film", url="https://www.villagecinemas.gr/el/movie/film"
        )
        m_state = {
            "notified_dates": [],
            "consecutive_failures": 0,
            "failure_alert_sent": False,
        }

        # 1st failure: below threshold of 2
        watcher.handle_failure(
            movie,
            m_state,
            "HTTP 503",
            "2026-12-12 12:00:00",
            threshold=2,
            ntfy_topic="topic",
            ntfy_server="https://ntfy.sh",
            ntfy_token=None,
            dry_run=False,
        )
        self.assertEqual(m_state["consecutive_failures"], 1)
        mock_send.assert_not_called()

        # 2nd failure in dry-run: still does not send
        watcher.handle_failure(
            movie,
            m_state,
            "HTTP 503",
            "2026-12-12 12:15:00",
            threshold=2,
            ntfy_topic="topic",
            ntfy_server="https://ntfy.sh",
            ntfy_token=None,
            dry_run=True,
        )
        mock_send.assert_not_called()
        self.assertFalse(m_state["failure_alert_sent"])

        # Real failure above threshold: sends once
        watcher.handle_failure(
            movie,
            m_state,
            "HTTP 503",
            "2026-12-12 12:30:00",
            threshold=2,
            ntfy_topic="topic",
            ntfy_server="https://ntfy.sh",
            ntfy_token=None,
            dry_run=False,
        )
        mock_send.assert_called_once()
        self.assertTrue(m_state["failure_alert_sent"])

        # Subsequent failure: suppressed since alert already sent
        watcher.handle_failure(
            movie,
            m_state,
            "HTTP 503",
            "2026-12-12 12:45:00",
            threshold=2,
            ntfy_topic="topic",
            ntfy_server="https://ntfy.sh",
            ntfy_token=None,
            dry_run=False,
        )
        self.assertEqual(mock_send.call_count, 1)

    def test_main_exits_cleanly_when_no_movies_enabled(self) -> None:
        repo_config = Path(__file__).resolve().parent.parent / "movies.yaml"
        exit_code = watcher.main(["--config", str(repo_config)])
        self.assertEqual(exit_code, 0)

    def test_main_errors_without_ntfy_topic_when_movies_enabled(self) -> None:
        yaml_content = """
movies:
  - name: "Enabled Movie"
    url: "https://www.villagecinemas.gr/el/movie/test"
    enabled: true
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "movies.yaml"
            path.write_text(yaml_content, encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True):
                exit_code = watcher.main(["--config", str(path)])
        self.assertEqual(exit_code, 1)


if __name__ == "__main__":
    unittest.main()
