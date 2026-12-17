"""Synthetic EDI corpus: generator, loader, validator."""
import os
from pathlib import Path


def load_dotenv(path=Path(__file__).resolve().parent.parent / ".env"):
    """Load the repo's gitignored .env; variables already set (CI, Fly) win.

    Called where a script connects, not on import, so the test suite's
    integration switches still read only the real environment.
    """
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, val = line.strip().partition("=")
            if sep and key and not key.startswith("#"):
                os.environ.setdefault(key.strip(), val.strip().strip("'\""))
