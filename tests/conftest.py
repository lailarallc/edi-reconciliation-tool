"""Shared test setup: no test reads this repo's real .env.

The scripts load the gitignored .env for any variable that is not set, so a
test that unsets DATABASE_URL to reach a fallback would get it back from .env
and test the wrong path. CI has no .env; a developer's folder does. Variables
set in the real environment are unaffected.
"""

import pathlib

import pytest

DOTENV = pathlib.Path(__file__).resolve().parent.parent / ".env"


@pytest.fixture(autouse=True)
def hide_dotenv(monkeypatch):
    real = pathlib.Path.is_file
    monkeypatch.setattr(pathlib.Path, "is_file", lambda self, **kw: self != DOTENV and real(self, **kw))
