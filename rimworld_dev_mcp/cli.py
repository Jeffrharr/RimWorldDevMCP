"""`rwdev` — a thin terminal client over the same transport the MCP server uses.

Exists for two reasons: it's usable by a human debugging a live RimWorld by hand, and it lets the
whole channel be exercised end-to-end without standing up the MCP server. Every subcommand prints
JSON so it composes with `jq`.
"""

from __future__ import annotations

import argparse
import json
import sys

from .transport import FileQueueTransport, LiveTimeoutError, NoLiveGameError


def _print(obj) -> None:
    print(json.dumps(obj, indent=2))


def _kv_pairs(pairs: list[str]) -> dict:
    out: dict[str, str] = {}
    for pair in pairs:
        key, _, value = pair.partition("=")
        out[key] = value
    return out


def _emit_response(resp) -> int:
    _print({"ok": resp.ok, "action": resp.action, "result": resp.result,
            "error": resp.error, "ticksGame": resp.ticks_game})
    return 0 if resp.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rwdev", description="Drive RimWorld dev-actions live.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="show the live game's heartbeat (or that none is reachable)")
    sub.add_parser("list-actions", help="print the current game's dev-action catalog")
    sub.add_parser("list-probes", help="print the current game's registered probes")

    p_probe = sub.add_parser("probe", help="read a numeric probe")
    p_probe.add_argument("name")

    p_shot = sub.add_parser("screenshot", help="capture a screenshot, print its path")
    p_shot.add_argument("name", nargs="?", default=None)

    p_time = sub.add_parser("set-time", help="set the hour of day (0..24)")
    p_time.add_argument("hour", type=float)

    p_tile = sub.add_parser("set-tile", help="override latitude (degrees)")
    p_tile.add_argument("latitude", type=float)

    p_ff = sub.add_parser("fast-forward", help="advance the game by N ticks")
    p_ff.add_argument("ticks", type=int)

    p_dev = sub.add_parser("dev-action", help="invoke any action by name (native or harness)")
    p_dev.add_argument("name")
    p_dev.add_argument("args", nargs="*", help="key=value pairs")

    args = parser.parse_args(argv)
    tx = FileQueueTransport()

    try:
        return _dispatch(tx, args)
    except NoLiveGameError as e:
        _print({"ok": False, "error": str(e)})
        return 2
    except LiveTimeoutError as e:
        _print({"ok": False, "error": str(e)})
        return 3


def _dispatch(tx: FileQueueTransport, args) -> int:
    if args.cmd == "status":
        status = tx.read_status()
        _print(status.as_dict() if status else {"live": False})
        return 0 if status else 1

    if args.cmd == "list-actions":
        catalog = tx.read_catalog()
        _print((catalog or {}).get("Actions", []) if catalog else {"live": False})
        return 0 if catalog else 1

    if args.cmd == "list-probes":
        catalog = tx.read_catalog()
        _print((catalog or {}).get("Probes", []) if catalog else {"live": False})
        return 0 if catalog else 1

    if args.cmd == "probe":
        return _emit_response(tx.send("Probe", {"probeName": args.name}))
    if args.cmd == "screenshot":
        payload = {"fileName": args.name} if args.name else {}
        return _emit_response(tx.send("Screenshot", payload, timeout_ms=30000))
    if args.cmd == "set-time":
        return _emit_response(tx.send("SetTime", {"hour": args.hour}))
    if args.cmd == "set-tile":
        return _emit_response(tx.send("SetTile", {"latitude": args.latitude}))
    if args.cmd == "fast-forward":
        # Fast-forwarding N ticks takes real wall-clock time even at Superfast; give it headroom.
        timeout = max(15000, args.ticks * 20)
        return _emit_response(tx.send("FastForward", {"ticks": args.ticks}, timeout_ms=timeout))
    if args.cmd == "dev-action":
        return _emit_response(tx.send(args.name, _kv_pairs(args.args)))

    return 1


if __name__ == "__main__":
    sys.exit(main())
