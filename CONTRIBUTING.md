# Contributing

Contributions, bug reports, and feature ideas are welcome!

## Getting Started

1. Fork the repository and clone your fork locally.
2. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   playwright install chromium
   ```
3. Run the test suite:
   ```bash
   python3 -m unittest discover -s tests -v
   ```

## Guidelines

- Keep `movies.yaml` free of personal/hardcoded active movie entries and keep `state.json` reset to `{"movies": {}}` in pull requests.
- Add or update unit tests in `tests/test_watcher.py` when changing date parsing, configuration loading, or notification logic.
- Test scraping changes locally with `--dry-run` before opening a PR:
  ```bash
  python3 imax_watcher.py --config path/to/your_movies.yaml --dry-run
  ```
- Keep polling intervals respectful of target websites (avoid aggressive sub-15-minute schedules in default workflow templates).

## Opening a Pull Request

1. Create a descriptive branch from `main`.
2. Ensure all tests pass (`python3 -m unittest discover -s tests -v`).
3. Open a pull request explaining what changed and why.
