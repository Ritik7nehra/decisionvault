"""The worker for interrupted writes to Jira: find out what happened, and record it.

The record of each call is written before the call is made, so a crash leaves it marked
"started". This asks Jira whether the issue exists. It never creates one. Run it on a schedule
(nothing here schedules it), with the same settings as the application.

    python scripts/recover_calls.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402


def main() -> int:
    print(f"Recovered {app.state.orchestration.recover_all()} interrupted call(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
