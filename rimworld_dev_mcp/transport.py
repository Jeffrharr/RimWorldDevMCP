"""Transport between this client and the in-game listener.

The contract (protocol.py) is deliberately separate from HOW bytes move, so the transport is an
abstract base with a file-queue implementation today. A future HTTP/TCP transport implements the
same `Transport` interface and every caller (the CLI, the MCP server) keeps working unchanged.

File-queue mechanics: write a request file, poll for the correlated response file. Every write is
tmp-then-rename (`os.replace`, atomic on a single filesystem) so the listener never reads a partial
file — matching the mod's AtomicWrite on the other side.
"""

from __future__ import annotations

import abc
import itertools
import os
import threading
import time
import uuid

from . import paths
from .protocol import LiveResponse, LiveStatus, build_request_json

# A heartbeat older than this means no live game is currently reachable (the mod only writes
# status.json while a map is loaded and the channel is armed, ~once/second).
STALE_SECONDS = 10.0

_POLL_INTERVAL = 0.05


class NoLiveGameError(RuntimeError):
    """No armed, map-loaded RimWorld is currently reachable."""


class LiveTimeoutError(TimeoutError):
    """The listener did not answer a command within its timeout."""


class Transport(abc.ABC):
    @abc.abstractmethod
    def send(self, action: str, args: dict | None = None, timeout_ms: int = 15000) -> LiveResponse:
        ...

    @abc.abstractmethod
    def read_status(self) -> LiveStatus | None:
        ...

    @abc.abstractmethod
    def read_catalog(self) -> dict | None:
        ...

    def is_live(self) -> bool:
        return self.read_status() is not None


class FileQueueTransport(Transport):
    def __init__(self) -> None:
        # Seed the sequence from wall-clock ms so seqs keep increasing across client restarts; the
        # mod only relies on relative ordering among pending requests, but a monotonic seed avoids a
        # fresh client reusing a just-used number.
        self._seq = itertools.count(int(time.time() * 1000))
        self._lock = threading.Lock()

    def _next_seq(self) -> int:
        with self._lock:
            return next(self._seq)

    def read_status(self) -> LiveStatus | None:
        path = paths.status_path()
        try:
            age = time.time() - os.path.getmtime(path)
            if age > STALE_SECONDS:
                return None
            return LiveStatus.from_json(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def read_catalog(self) -> dict | None:
        import json

        try:
            return json.loads(paths.catalog_path().read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def send(self, action: str, args: dict | None = None, timeout_ms: int = 15000) -> LiveResponse:
        if not self.is_live():
            raise NoLiveGameError(
                "No live RimWorld reachable — launch the game with the harness mod's "
                "'Enable Claude live dev channel' setting on and a save loaded."
            )

        seq = self._next_seq()
        req_id = uuid.uuid4().hex
        req_path = paths.requests_dir() / f"{seq:020d}-{req_id}.json"
        resp_path = paths.responses_dir() / f"{req_id}.json"

        paths.requests_dir().mkdir(parents=True, exist_ok=True)
        _atomic_write(req_path, build_request_json(
            req_id=req_id, seq=seq, action=action, args=args or {}, timeout_ms=timeout_ms))

        try:
            return self._await_response(resp_path, timeout_ms)
        finally:
            _try_unlink(req_path)  # if the listener never claimed it, don't leave it lingering

    def _await_response(self, resp_path, timeout_ms: int) -> LiveResponse:
        deadline = time.time() + timeout_ms / 1000.0
        while time.time() < deadline:
            if resp_path.exists():
                text = resp_path.read_text(encoding="utf-8")
                _try_unlink(resp_path)
                return LiveResponse.from_json(text)
            time.sleep(_POLL_INTERVAL)
        raise LiveTimeoutError(f"no response within {timeout_ms}ms (is the game still running?)")


def _atomic_write(path, content: str) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, path)


def _try_unlink(path) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
