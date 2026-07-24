"""Fixed filesystem rendezvous shared with the in-game listener.

Both this client and the RimWorldTestHarness mod's LiveCommandDriver derive the SAME session
directory from the XDG cache convention, with no env-var handshake — that's what lets the client
reach a game that was launched normally through Steam (which never sets any of our env vars).

Keep these paths byte-for-byte in sync with LiveCommandDriver.SessionDir() on the C# side.
"""

from __future__ import annotations

import os
from pathlib import Path


def session_dir() -> Path:
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(Path.home(), ".cache")
    return Path(cache) / "rimworld-dev-mcp" / "live"


def requests_dir() -> Path:
    return session_dir() / "requests"


def responses_dir() -> Path:
    return session_dir() / "responses"


def screenshots_dir() -> Path:
    return session_dir() / "screenshots"


def catalog_path() -> Path:
    return session_dir() / "catalog.json"


def status_path() -> Path:
    return session_dir() / "status.json"
