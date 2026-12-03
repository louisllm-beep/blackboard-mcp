"""Settings, read from environment variables (all optional)."""
import os
from pathlib import Path


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


# Your school's Blackboard Learn (Ultra) address.
BASE_URL = os.environ.get("BB_BASE_URL", "https://blackboard.ie.edu").rstrip("/")

# Session, browser profile and logs. Stays on this machine.
STATE_DIR = Path(os.environ.get("BB_STATE_DIR", "~/.blackboard-mcp")).expanduser()

# Where course files are downloaded: <BB_DOWNLOAD_DIR>/<course name>/
DOWNLOAD_DIR = Path(os.environ.get("BB_DOWNLOAD_DIR", "~/Blackboard")).expanduser()

# One folder per assignment, used for (optional) submissions.
SUBMIT_DIR = Path(os.environ.get("BB_SUBMIT_DIR", "~/Blackboard/to-submit")).expanduser()

# Submitting is OFF unless you opt in. Read-only otherwise.
SUBMIT_ENABLED = _flag("BB_ENABLE_SUBMIT")
