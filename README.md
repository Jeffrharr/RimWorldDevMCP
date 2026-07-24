# RimWorldDevMCP

An MCP server (and matching `rwdev` CLI) that drives **RimWorld dev-actions against a live, running
game** — set the time, fast-forward, read a numeric probe, grab a screenshot, or invoke any of
RimWorld's own dev-actions — and gets results back interactively.

It's a **companion**: it talks to whatever RimWorld you already have open (with the harness mod's
live channel armed). It never launches the game, never rewrites your config, and does nothing while
the channel is off — light enough to leave installed. Reproducible, scripted test runs stay in
[`RimWorldTestHarness`](../RimWorldTestHarness)'s batch runner; this is the interactive half.

## How it works

```
Claude / you ──► MCP server / rwdev CLI ──┐
                                          │  file queue (atomic JSON) under
   ~/.cache/rimworld-dev-mcp/live/        │  XDG cache — no env-var handshake
     requests/  responses/  screenshots/  │
     catalog.json  status.json            ▼
   RimWorld (running) ──► RimWorldTestHarness mod (LiveCommandDriver) drains it each tick
```

The mod and this client derive the **same** session directory from the XDG cache convention, so a
game launched normally through Steam is reachable with no setup beyond arming the channel. The wire
contract (`rimworld_dev_mcp/protocol.py` ⇄ `RimWorldTestHarness/Shared/LiveProtocol.cs`) is decoupled
from the file transport, so a future HTTP transport can drop in unchanged.

## Setup

1. **Install & arm the mod.** Enable `RimWorldTestHarness` in your modlist, launch RimWorld, load a
   save, then in **Options → Mod Settings → RimWorld Test Harness** tick **"Enable Claude live dev
   channel."** (Off by default; the mod does nothing until you tick it.)

2. **Install this package.**
   ```bash
   cd /home/deck/Developer/RimWorldMods/RimWorldDevMCP
   pip install -e .          # pulls fastmcp; the CLI/transport are stdlib-only
   ```

3. **Register the MCP server** with Claude Code:
   ```bash
   claude mcp add rimworld-dev -- rimworld-dev-mcp
   ```
   or add it to `.mcp.json`:
   ```json
   { "mcpServers": { "rimworld-dev": { "command": "rimworld-dev-mcp" } } }
   ```

## Tools

| Tool | Kind | What it does |
|---|---|---|
| `game_status()` | read | heartbeat: is a live game present, current tick/day/hour/speed |
| `list_actions()` | read | dev-actions available in the loaded modset (harness + native `[DebugAction]`) |
| `list_probes()` | read | numeric probes the loaded modset exposes |
| `read_probe(name)` | read | read one probe's value |
| `screenshot(name?)` | read | capture the current view, returned as an image |
| `set_time(hour)` | **write** | jump the clock to an hour (0..24) |
| `set_tile(latitude)` | **write** | override map latitude (testing override, not a real move) |
| `fast_forward(ticks)` | **write** | advance N ticks, then restore the prior time speed |
| `dev_action(name, args)` | varies | invoke any listed action by name (the generic escape hatch) |

Because the catalog is per-modset, call `list_actions()` / `list_probes()` once a save is loaded to
see what's actually available.

## CLI

The same actions from a terminal (handy for debugging by hand, and for exercising the channel
without the MCP server):

```bash
rwdev status
rwdev list-probes
rwdev probe shadow_lean
rwdev set-time 20
rwdev screenshot dusk.png
rwdev dev-action SetSeason dayOfYear=45
```

## Tests

```bash
python3 -m unittest discover -s tests      # stdlib only, no game needed
```

Covers request/response correlation, timeout cleanup, heartbeat staleness, and case-insensitive
parsing against an in-thread fake listener.

### End-to-end smoke test (`scripts/live_smoke.sh`)

Proves the whole loop against a real game. With RimWorld **closed**, it deploys the harness, arms the
channel via the settings file, launches a throwaway `-quicktest` colony (with crash-retry), drives
`rwdev` through status / catalog / screenshot / set-time / dev-action, checks each produced a real
result, then restores everything it touched.

```bash
scripts/live_smoke.sh
# verify an unmerged harness build:  RWTH_HARNESS_REPO=/path/to/worktree scripts/live_smoke.sh
```

It refuses to run while a real RimWorld is open (ignoring defunct/zombie processes) so it can't
disturb a live game.

## Limits (v1)

- **Companion-only** — talks to a running game; doesn't launch one. Use the harness batch runner for
  reproducible, from-scratch runs.
- **Native dev-actions**: only zero-arg `DebugActionType.Action` entries are invokable. Tool-type
  actions (which need a click target) are listed but not yet callable. Some `Action` entries open a
  UI dialog rather than doing something headless.
- **One command at a time**, executed on the game's main tick thread in FIFO order.
