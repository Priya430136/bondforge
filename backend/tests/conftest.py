"""Keep the test process isolated from any developer or deployment database."""

from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["BONDFORGE_ENV"] = "test"
