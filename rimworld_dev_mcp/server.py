"""FastMCP server exposing RimWorld dev-actions as tools.

This is a thin, stateless client: it owns no game process and swaps no config. It talks to whatever
RimWorld is currently running with the harness mod's live channel armed (see the README). Discovery
tools return the live catalog, which reflects the loaded modset — so `list_actions()` / `list_probes()`
should be called after a game/save is up to learn what's actually available right now.

Only this module needs `fastmcp`; the transport underneath is stdlib-only.
"""

from __future__ import annotations

from fastmcp import FastMCP

from .protocol import LiveResponse
from .transport import FileQueueTransport

try:
    # FastMCP returns file/image content by returning an Image object from a tool.
    from fastmcp.utilities.types import Image
except Exception:  # pragma: no cover - depends on installed fastmcp version
    Image = None  # type: ignore[assignment]

mcp = FastMCP("rimworld-dev")
_tx = FileQueueTransport()


def _send(action: str, args: dict | None = None, timeout_ms: int = 15000) -> LiveResponse:
    """Send one command and surface a failed action as an exception so Claude sees a clear error."""
    resp = _tx.send(action, args or {}, timeout_ms=timeout_ms)
    if not resp.ok:
        raise RuntimeError(resp.error or f"{action} failed")
    return resp


# --- discovery (read-only) --------------------------------------------------------------------

@mcp.tool
def game_status() -> dict:
    """Is a live RimWorld reachable, and what's its current world state?

    Returns the heartbeat (tick, day-of-year, hour, time speed, in-flight command) or {"live": false}
    when no armed, map-loaded game is present.
    """
    status = _tx.read_status()
    return status.as_dict() if status else {"live": False}


@mcp.tool
def list_actions() -> list:
    """List the dev-actions available in the CURRENTLY LOADED game (changes with the modset).

    Includes both this harness's verbs and RimWorld's own [DebugAction]s discovered at runtime. Each
    entry notes its source (harness|native), whether it's currently available, and whether it's
    directly invokable (tool-type actions needing a click target are listed but not invokable yet).
    """
    catalog = _tx.read_catalog()
    return (catalog or {}).get("Actions", [])


@mcp.tool
def list_probes() -> list:
    """List the numeric probes the currently-loaded modset exposes (name + optional desc/unit)."""
    catalog = _tx.read_catalog()
    return (catalog or {}).get("Probes", [])


@mcp.tool
def read_probe(name: str) -> dict:
    """Read a numeric probe by name (see list_probes). Read-only; safe against a game in play."""
    resp = _send("Probe", {"probeName": name})
    return {"name": name, "value": resp.result.get("value"), "ticksGame": resp.ticks_game}


@mcp.tool
def screenshot(name: str | None = None):
    """Capture a screenshot of the current camera view and return it as an image.

    Read-only. `name` optionally sets the output filename; otherwise one is auto-generated.
    """
    payload = {"fileName": name} if name else {}
    resp = _send("Screenshot", payload, timeout_ms=30000)
    path = resp.result.get("path")
    if not path:
        raise RuntimeError("screenshot succeeded but returned no path")
    if Image is not None:
        return Image(path=path)
    return {"path": path}


# --- live actions (state-changing) ------------------------------------------------------------

@mcp.tool
def set_time(hour: float) -> dict:
    """STATE-CHANGING: jump the current game's clock to `hour` (0..24) on the same day."""
    resp = _send("SetTime", {"hour": hour})
    return {"ok": True, "ticksGame": resp.ticks_game}


@mcp.tool
def set_tile(latitude: float) -> dict:
    """STATE-CHANGING: override the map's latitude (degrees). Stays in effect until cleared/restart.

    Note: this fakes what WorldGrid.LongLatOf reports rather than regenerating the tile, so derived
    values may not fully recompute — it's a testing override, not a real relocation.
    """
    resp = _send("SetTile", {"latitude": latitude})
    return {"ok": True, "latitude": resp.result.get("latitude"), "ticksGame": resp.ticks_game}


@mcp.tool
def fast_forward(ticks: int) -> dict:
    """STATE-CHANGING: advance the game by `ticks` game-ticks, then restore the prior time speed.

    This takes real wall-clock time even at max speed, so the timeout scales with `ticks`.
    """
    timeout = max(15000, ticks * 20)
    resp = _send("FastForward", {"ticks": ticks}, timeout_ms=timeout)
    return {"ok": True, "ticksGame": resp.ticks_game}


@mcp.tool
def dev_action(name: str, args: dict | None = None) -> dict:
    """Invoke any action from list_actions() by name — a harness verb OR a native [DebugAction].

    The generic escape hatch for actions without a dedicated tool above (including ones a mod
    registers). Native tool-type actions that need a click target aren't invokable this way yet.
    """
    resp = _send(name, args or {})
    return {"ok": True, "action": name, "result": resp.result, "ticksGame": resp.ticks_game}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
