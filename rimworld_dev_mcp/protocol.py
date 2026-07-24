"""Python mirror of RimWorldTestHarness/Shared/LiveProtocol.cs.

The channel is parsed by two independent implementations (the C# listener and this client), so this
module is the single place the wire shapes live on the Python side. The C# side writes compact
PascalCase JSON and reads case-insensitively; we do the same in reverse: read case-insensitively
(so we tolerate whatever casing the mod emits) and write PascalCase requests (the canonical form).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field


def _ci(d: dict, key: str, default=None):
    """Case-insensitive dict lookup — the C# writer uses PascalCase keys."""
    lower = key.lower()
    for k, v in d.items():
        if k.lower() == lower:
            return v
    return default


def build_request_json(*, req_id: str, seq: int, action: str, args: dict, timeout_ms: int) -> str:
    """Serialize one command. PascalCase keys match the canonical C# format exactly."""
    return json.dumps(
        {
            "Id": req_id,
            "Seq": seq,
            "Action": action,
            "Args": {str(k): str(v) for k, v in (args or {}).items()},
            "TimeoutMs": timeout_ms,
        },
        separators=(",", ":"),
    )


@dataclass
class LiveResponse:
    id: str = ""
    seq: int = 0
    ok: bool = False
    action: str = ""
    result: dict = field(default_factory=dict)
    error: str | None = None
    ticks_game: int = 0

    @staticmethod
    def from_json(text: str) -> "LiveResponse":
        d = json.loads(text)
        return LiveResponse(
            id=_ci(d, "Id", ""),
            seq=int(_ci(d, "Seq", 0)),
            ok=bool(_ci(d, "Ok", False)),
            action=_ci(d, "Action", ""),
            result=_ci(d, "Result", {}) or {},
            error=_ci(d, "Error", None),
            ticks_game=int(_ci(d, "TicksGame", 0)),
        )


@dataclass
class LiveStatus:
    harness_loaded: bool = False
    map_loaded: bool = False
    ticks_game: int = 0
    day_of_year: int = 0
    hour_float: float = 0.0
    time_speed: str = ""
    in_flight: str | None = None
    processed_seq: int = 0
    updated_at_tick: int = 0

    @staticmethod
    def from_json(text: str) -> "LiveStatus":
        d = json.loads(text)
        return LiveStatus(
            harness_loaded=bool(_ci(d, "HarnessLoaded", False)),
            map_loaded=bool(_ci(d, "MapLoaded", False)),
            ticks_game=int(_ci(d, "TicksGame", 0)),
            day_of_year=int(_ci(d, "DayOfYear", 0)),
            hour_float=float(_ci(d, "HourFloat", 0.0)),
            time_speed=_ci(d, "TimeSpeed", ""),
            in_flight=_ci(d, "InFlight", None),
            processed_seq=int(_ci(d, "ProcessedSeq", 0)),
            updated_at_tick=int(_ci(d, "UpdatedAtTick", 0)),
        )

    def as_dict(self) -> dict:
        return {
            "harnessLoaded": self.harness_loaded,
            "mapLoaded": self.map_loaded,
            "ticksGame": self.ticks_game,
            "dayOfYear": self.day_of_year,
            "hourFloat": self.hour_float,
            "timeSpeed": self.time_speed,
            "inFlight": self.in_flight,
            "processedSeq": self.processed_seq,
        }
