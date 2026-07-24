# RimWorldDevMCP — design notes

## Problem

Interacting with a running RimWorld for development means launching the game and clicking through
dev-mode tools by hand, every time. `RimWorldTestHarness` automates a *batch* form of this (a scripted
`ScenarioSpec` runs, writes a report, quits), but it's one-shot and non-interactive. What was missing:
issue **one dev-action at a time against a game that's already open** — set the time, read a probe,
grab a screenshot — and get each result back live, for debugging and one-off tasks.

## Approach: a companion, not a controller

This is a **companion client**. It talks to whatever RimWorld is currently running (with the harness
mod's live channel armed); it does not launch the game, supervise its process, or rewrite
`ModsConfig.xml`/`autostart.rws`. That keeps it light enough to leave installed and armed during
normal play, and it sidesteps the heavy, stateful lifecycle the batch runner needs. Reproducible,
from-scratch runs stay in the harness batch runner — the two are complementary, not competing.

Consequence: minimally invasive defaults. The mod side never forces DevMode and never touches time
speed except for an explicit `fast_forward` (which restores the prior speed afterward). Read actions
(`read_probe`, `screenshot`, `game_status`) are always safe against a game in play.

## Why a file queue (not HTTP)

Every game-state mutation has to happen on RimWorld's main tick thread. An in-process HTTP listener
in the mod would accept on a background thread and *still* have to marshal each command onto the tick
loop — rebuilding the same queue, plus a socket and a GC-pressure background thread on Mono. So the
transport is a file-based request/response queue the mod drains each frame:

- Matches the harness's existing "pure-data JSON + poll for a file" idiom exactly.
- No new mod dependency, no port lifecycle, no loopback concerns under `--no-sandbox`.
- Latency is dominated by the client's ~50ms poll — irrelevant for a human-in-the-loop tool.

The one real cost (both sides poll) is acceptable and is already how the batch runner detects
completion.

### Rendezvous with no handshake

The mod and this client both derive the **same** session directory
(`$XDG_CACHE_HOME/rimworld-dev-mcp/live`, else `~/.cache/...`) from the XDG convention. That's what
lets a game launched normally through Steam — which sets none of our env vars — be reachable with no
setup beyond arming the channel. `paths.py` (Python) and `LiveCommandDriver.SessionDir()` (C#) must
stay byte-for-byte identical.

### Atomicity

Every write on both sides is tmp-then-rename (`os.replace` / C# `File.Replace`), atomic on one
filesystem, so a reader never sees a partial file. Requests are `<seq>-<id>.json`; the mod claims one
by deleting it and replies under `<id>.json`; the client correlates by `id` and cleans up. A
timed-out request is removed by the client so it can't be picked up late.

## Transport is decoupled from the contract

`protocol.py` (the wire shapes) is deliberately separate from `transport.py` (how bytes move).
`Transport` is an ABC with today's `FileQueueTransport`; an HTTP/TCP transport can implement the same
interface and every caller — CLI and MCP server — keeps working unchanged. This mirrors the C# side,
where `Shared/LiveProtocol.cs` is pure DTOs with no transport assumptions. It's why the request/parse
code would survive a move to HTTP verbatim.

## Why MCP *and* a CLI over one transport

The dynamic catalog is the crux: which dev-actions/probes exist depends on the loaded modset, so it
can't live in static MCP tool schemas. It's discovered at runtime — the mod emits `catalog.json` on
map load and a `list_actions`/`list_probes` tool returns it. Given discovery is data either way, the
client surface is a free choice, so we ship both over the same `transport.py`:

- **MCP server** (`server.py`) — typed tools always in Claude's context, no per-call Bash prompts,
  native image returns for screenshots. Needs `fastmcp`.
- **CLI** (`rwdev`) — the same actions for a human at a terminal, and a dependency-free way to
  exercise the whole channel without standing up the server. Stdlib only.

## Tool surface: typed verbs + a generic escape hatch

Typed tools cover the stable verbs (`read_probe`, `screenshot`, `set_time`, `set_tile`,
`fast_forward`) for ergonomics. `dev_action(name, args)` reaches anything else in the catalog —
including RimWorld's own `[DebugAction]`s and actions a mod registers — without a server update. So
the surface stays convenient without going stale as the modset changes.

## Liveness

The mod writes `status.json` ~once/second while a map is loaded and the channel is armed. The client
treats a heartbeat older than `STALE_SECONDS` (or a missing file) as "no live game," and refuses to
send commands into the void — surfacing a clear error instead of hanging until timeout.

## Known limits (v1)

- Companion-only; launching a reproducible session is the harness batch runner's job.
- Native dev-actions: only zero-arg `DebugActionType.Action` entries are invokable. Tool-type actions
  (need a click target) are listed but not callable yet; some `Action` entries open a UI dialog
  rather than doing something headless, which the channel can't distinguish.
- Commands run one at a time, FIFO, on the main tick thread.
