#!/usr/bin/env bash
# live_smoke.sh — end-to-end proof that the live companion channel actually works.
#
# Launches a throwaway RimWorld (-quicktest fresh colony) with the harness mod loaded and the live
# channel armed, then drives it through the rwdev CLI (status, catalog, screenshot, set-time, a
# native dev-action) and checks each produced a real result. Everything it changes on the host
# (a Mods symlink, ModsConfig.xml, the mod-settings file, autostart.rws) is backed up and restored on
# exit, and it refuses to run while a real RimWorld is already open so it can't disturb a live game.
#
# Usage:  scripts/live_smoke.sh
set -uo pipefail

RIMWORLD="/home/deck/.local/share/Steam/steamapps/common/RimWorld"
MODS_DIR="$RIMWORLD/Mods"
CONFIG_DIR="/home/deck/.config/unity3d/Ludeon Studios/RimWorld by Ludeon Studios"
PLAYER_LOG="$CONFIG_DIR/Player.log"
CONFIG_SUB="$CONFIG_DIR/Config"
MODSCONFIG="$CONFIG_SUB/ModsConfig.xml"
SETTINGS_FILE="$CONFIG_SUB/Mod_RimWorldTestHarness_HarnessMain.xml"
SAVES_DIR="$CONFIG_DIR/Saves"
AUTOSTART="$SAVES_DIR/autostart.rws"
LIVE_DIR="$HOME/.cache/rimworld-dev-mcp/live"
STDERR_LOG="/tmp/rwlive_stderr.log"

# Override to point at a worktree build when verifying an unmerged harness change.
HARNESS_REPO="${RWTH_HARNESS_REPO:-/home/deck/Developer/RimWorldMods/RimWorldTestHarness}"
MCP_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RWDEV=("$MCP_REPO/.venv/bin/python" -m rimworld_dev_mcp.cli)

MODSCONFIG_BAK=/tmp/rwlive_modsconfig.bak.xml
SETTINGS_BAK=/tmp/rwlive_settings.bak.xml
AUTOSTART_BAK=/tmp/rwlive_autostart.bak.rws

log()  { echo "[live_smoke] $*"; }
fail() { echo "[live_smoke] FAIL: $*" >&2; exit 1; }

# A defunct/zombie RimWorldLinux (exited but not yet reaped by its parent) still shows up in
# pgrep -x but isn't a running game, so only count processes in a live state.
rimworld_alive() {
    local p st
    for p in $(pgrep -x RimWorldLinux 2>/dev/null); do
        st=$(awk '{print $3}' "/proc/$p/stat" 2>/dev/null)
        [[ -n "$st" && "$st" != Z* ]] && return 0
    done
    return 1
}

# --------------------------------------------------------------------------- preflight
rimworld_alive && fail "RimWorld is already running — close it first (this test launches its own throwaway instance)."
[[ -x "$RIMWORLD/RimWorldLinux" ]] || fail "RimWorldLinux not found at $RIMWORLD"
[[ -f "$HARNESS_REPO/1.6/Assemblies/RimWorldTestHarness.dll" ]] || fail "harness DLL missing — run $HARNESS_REPO/build.sh first."
[[ -x "$MCP_REPO/.venv/bin/python" ]] || fail "venv missing — create it: python3 -m venv $MCP_REPO/.venv && $MCP_REPO/.venv/bin/pip install -e $MCP_REPO"
command -v jq >/dev/null || fail "jq not found on PATH."

# --------------------------------------------------------------------------- teardown
CREATED_SYMLINK=0
SETTINGS_EXISTED=0
AUTOSTART_EXISTED=0
RW_PID=""

cleanup() {
    log "--- teardown ---"
    [[ -n "$RW_PID" ]] && kill -9 "$RW_PID" 2>/dev/null
    pkill -9 -x RimWorldLinux 2>/dev/null
    [[ -f "$MODSCONFIG_BAK" ]] && cp "$MODSCONFIG_BAK" "$MODSCONFIG" && log "restored ModsConfig.xml"
    if [[ $SETTINGS_EXISTED -eq 1 ]]; then cp "$SETTINGS_BAK" "$SETTINGS_FILE"; else rm -f "$SETTINGS_FILE"; fi
    if [[ $AUTOSTART_EXISTED -eq 1 ]]; then cp "$AUTOSTART_BAK" "$AUTOSTART"; else rm -f "$AUTOSTART"; fi
    [[ $CREATED_SYMLINK -eq 1 ]] && rm -f "$MODS_DIR/RimWorldTestHarness" && log "removed harness symlink"
    log "teardown done."
}
trap cleanup EXIT INT TERM

# --------------------------------------------------------------------------- deploy harness
if [[ ! -e "$MODS_DIR/RimWorldTestHarness" ]]; then
    ln -s "$HARNESS_REPO" "$MODS_DIR/RimWorldTestHarness"
    CREATED_SYMLINK=1
    log "symlinked harness into Mods."
else
    log "harness already present in Mods (leaving as-is)."
fi

# --------------------------------------------------------------------------- back up host state
cp "$MODSCONFIG" "$MODSCONFIG_BAK" || fail "no ModsConfig.xml — launch RimWorld once first."
[[ -f "$SETTINGS_FILE" ]] && { cp "$SETTINGS_FILE" "$SETTINGS_BAK"; SETTINGS_EXISTED=1; }
mkdir -p "$SAVES_DIR"
[[ -f "$AUTOSTART" ]] && { cp "$AUTOSTART" "$AUTOSTART_BAK"; AUTOSTART_EXISTED=1; }
rm -f "$AUTOSTART"   # ensure -quicktest generates a fresh colony rather than autoloading a save

# --------------------------------------------------------------------------- arm the live channel
# Seed the mod-settings file so HarnessMain reads enableLiveChannel=true at startup — no in-game
# clicking needed. Matches RimWorld's Scribe SettingsBlock format.
cat > "$SETTINGS_FILE" <<'XML'
<?xml version="1.0" encoding="utf-8"?>
<SettingsBlock>
  <ModSettings Class="RimWorldTestHarness.Mod.HarnessSettings">
    <enableLiveChannel>True</enableLiveChannel>
  </ModSettings>
</SettingsBlock>
XML
log "armed live channel via $SETTINGS_FILE"

# --------------------------------------------------------------------------- minimal ModsConfig
RIMWORLD="$RIMWORLD" python3 - "$MODSCONFIG" <<'PY'
import os, re, sys
path = sys.argv[1]
orig = open(path, encoding="utf-8").read()
version = (re.search(r"<version>(.*?)</version>", orig, re.S) or [None, ""])[1].strip() \
    if re.search(r"<version>(.*?)</version>", orig, re.S) else ""
known = (re.search(r"<knownExpansions>.*?</knownExpansions>", orig, re.S) or [None])[0] \
    if re.search(r"<knownExpansions>.*?</knownExpansions>", orig, re.S) else "<knownExpansions />"
dlcs = [("Royalty","ludeon.rimworld.royalty"),("Ideology","ludeon.rimworld.ideology"),
        ("Biotech","ludeon.rimworld.biotech"),("Anomaly","ludeon.rimworld.anomaly"),
        ("Odyssey","ludeon.rimworld.odyssey")]
data = os.path.join(os.environ["RIMWORLD"], "Data")
active = ["ludeon.rimworld"]
active += [pid for folder, pid in dlcs if os.path.isdir(os.path.join(data, folder))]
active += ["brrainz.harmony", "joof.rimworldtestharness"]
lis = "\n".join(f"    <li>{p}</li>" for p in active)
open(path, "w", encoding="utf-8").write(
    '<?xml version="1.0" encoding="utf-8"?>\n<ModsConfigData>\n'
    f"  <version>{version}</version>\n  <activeMods>\n{lis}\n  </activeMods>\n  {known}\n</ModsConfigData>\n")
print("[live_smoke] wrote minimal ModsConfig with:", ", ".join(active))
PY

# --------------------------------------------------------------------------- launch (with retry)
# RimWorld has a known flaky Boehm-GC crash during early startup, BEFORE any mod loads. run_test.sh
# retries on it; mirror that here — a death before the "RWTH: harness loaded" marker is treated as a
# flaky early crash and relaunched, a death after is a real failure.
log "--- launching RimWorld (-quicktest) ---"
launch_attempt=0
until grep -q "RWTH: harness loaded" "$PLAYER_LOG" 2>/dev/null; do
    launch_attempt=$((launch_attempt + 1))
    [[ $launch_attempt -gt 5 ]] && fail "RimWorld failed to load the harness in 5 attempts. See $PLAYER_LOG / $STDERR_LOG."
    pkill -9 -x RimWorldLinux 2>/dev/null; sleep 1
    rm -rf "$LIVE_DIR"; : > "$PLAYER_LOG"; : > "$STDERR_LOG"
    "$RIMWORLD/RimWorldLinux" --no-sandbox -quicktest -logfile "$PLAYER_LOG" 2>"$STDERR_LOG" &
    RW_PID=$!
    log "attempt $launch_attempt: PID $RW_PID — waiting for harness to load..."
    waited=0
    until grep -q "RWTH: harness loaded" "$PLAYER_LOG" 2>/dev/null; do
        kill -0 "$RW_PID" 2>/dev/null || { log "  died before harness load — flaky early crash, retrying."; break; }
        sleep 3; waited=$((waited + 3))
        [[ $waited -ge 90 ]] && { log "  no harness-load marker after 90s — retrying."; pkill -9 -x RimWorldLinux 2>/dev/null; break; }
    done
done
log "harness loaded (attempt $launch_attempt) — waiting for a live map..."

# Wait for the channel to come up: status.json present AND mapLoaded true.
elapsed=0
until [[ -f "$LIVE_DIR/status.json" ]] && [[ "$(jq -r '.MapLoaded // .mapLoaded // false' "$LIVE_DIR/status.json" 2>/dev/null)" == "true" ]]; do
    kill -0 "$RW_PID" 2>/dev/null || fail "RimWorld exited before the live channel came up. See $PLAYER_LOG / $STDERR_LOG."
    sleep 3; elapsed=$((elapsed+3))
    (( elapsed % 30 == 0 )) && log "  ...still waiting (${elapsed}s)"
    (( elapsed >= 360 )) && fail "timed out after ${elapsed}s waiting for a live map. Check $PLAYER_LOG for 'RWTH:' lines."
done
log "live channel is up after ${elapsed}s."

# --------------------------------------------------------------------------- drive it
PASS=1
check() { if [[ "$1" == "$2" ]] || [[ "$2" == "nonempty" && -n "$1" ]]; then echo "  ✓ $3"; else echo "  ✗ $3 (got: $1)"; PASS=0; fi; }

log "--- status ---"; "${RWDEV[@]}" status | tee /tmp/rwlive_status.json
check "$(jq -r '.mapLoaded' /tmp/rwlive_status.json)" "true" "status reports a live map"

log "--- catalog ---"
NATIVE=$("${RWDEV[@]}" list-actions | jq '[.[] | select(.Source=="native")] | length')
HARNESS=$("${RWDEV[@]}" list-actions | jq '[.[] | select(.Source=="harness")] | length')
log "  native dev-actions: $NATIVE, harness verbs: $HARNESS"
[[ "$NATIVE" -gt 0 ]] && echo "  ✓ native [DebugAction]s discovered ($NATIVE)" || { echo "  ✗ no native dev-actions in catalog"; PASS=0; }
[[ "$HARNESS" -ge 6 ]] && echo "  ✓ harness verbs present ($HARNESS)" || { echo "  ✗ harness verbs missing"; PASS=0; }

log "--- screenshot ---"
SHOT=$("${RWDEV[@]}" screenshot smoke_before.png | jq -r '.result.path // empty')
sleep 2
if [[ -n "$SHOT" && -s "$SHOT" ]]; then echo "  ✓ screenshot written: $SHOT ($(stat -c %s "$SHOT") bytes)"; else echo "  ✗ screenshot missing/empty"; PASS=0; fi

settime_check() {
    local target="$1" lo="$2" hi="$3" resp hour
    resp=$("${RWDEV[@]}" set-time "$target")
    log "  set-time $target -> $(echo "$resp" | jq -c '{ok,error,ticksGame}')"
    sleep 1
    hour=$("${RWDEV[@]}" status | jq -r '.hourFloat')
    log "  hourFloat now: $hour (want ~$target)"
    awk "BEGIN{exit !($hour>=$lo && $hour<=$hi)}" \
        && echo "  ✓ set-time $target moved the clock" \
        || { echo "  ✗ set-time $target did NOT move the clock"; PASS=0; }
}
log "--- set-time 15 (forward from ~6am) ---"; settime_check 15 13 17
log "--- set-time 3 (backward to dawn) ---";   settime_check 3 2 5

log "--- native dev-action via generic dispatch (SetSeason harness verb) ---"
DA=$("${RWDEV[@]}" dev-action SetSeason dayOfYear=45 | jq -r '.ok')
check "$DA" "true" "dev_action generic dispatch works"

log "--- screenshot after dawn (visual diff artifact) ---"
"${RWDEV[@]}" screenshot smoke_after.png >/dev/null; sleep 2

echo
if [[ $PASS -eq 1 ]]; then log "SMOKE TEST PASSED. Screenshots in $LIVE_DIR/screenshots/"; else fail "one or more checks failed (see ✗ above)."; fi
