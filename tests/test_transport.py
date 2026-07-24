"""Transport + protocol tests against a temp session dir — no game required.

Written with stdlib unittest so they run with `python3 -m unittest` on a bare interpreter (no
pytest install needed). They also run fine under `pytest` if it's available.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from rimworld_dev_mcp import paths, transport
from rimworld_dev_mcp.protocol import LiveResponse, LiveStatus, build_request_json


class TransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        os.environ["XDG_CACHE_HOME"] = self._tmp.name
        for d in (paths.requests_dir(), paths.responses_dir(), paths.screenshots_dir()):
            d.mkdir(parents=True, exist_ok=True)
        self.tx = transport.FileQueueTransport()

    def tearDown(self) -> None:
        os.environ.pop("XDG_CACHE_HOME", None)
        self._tmp.cleanup()

    def _write_status(self, **overrides) -> None:
        status = {
            "HarnessLoaded": True, "MapLoaded": True, "TicksGame": 100, "DayOfYear": 5,
            "HourFloat": 12.0, "TimeSpeed": "Paused", "InFlight": None, "ProcessedSeq": 0,
            "UpdatedAtTick": 100,
        }
        status.update(overrides)
        paths.status_path().write_text(json.dumps(status), encoding="utf-8")

    def test_no_live_game_when_status_missing(self):
        self.assertIsNone(self.tx.read_status())
        self.assertFalse(self.tx.is_live())

    def test_stale_status_reads_as_no_live_game(self):
        self._write_status()
        old = time.time() - (transport.STALE_SECONDS + 5)
        os.utime(paths.status_path(), (old, old))
        self.assertIsNone(self.tx.read_status())

    def test_fresh_status_parses(self):
        self._write_status(TimeSpeed="Superfast")
        status = self.tx.read_status()
        self.assertIsNotNone(status)
        self.assertEqual(status.time_speed, "Superfast")
        self.assertTrue(status.map_loaded)

    def test_send_without_live_game_raises(self):
        with self.assertRaises(transport.NoLiveGameError):
            self.tx.send("Probe", {"probeName": "x"})

    def test_send_correlates_and_cleans_up(self):
        self._write_status()

        # Stand in for the mod: watch the requests dir, answer the request, delete it.
        stop = threading.Event()

        def fake_listener():
            while not stop.is_set():
                files = list(paths.requests_dir().glob("*.json"))
                if files:
                    req = json.loads(files[0].read_text(encoding="utf-8"))
                    files[0].unlink()
                    resp = LiveResponse(
                        id=req["Id"], seq=req["Seq"], ok=True, action=req["Action"],
                        result={"value": "0.42"}, ticks_game=101)
                    paths.responses_dir().joinpath(f"{req['Id']}.json").write_text(
                        json.dumps({
                            "Id": resp.id, "Seq": resp.seq, "Ok": True, "Action": resp.action,
                            "Result": resp.result, "Error": None, "TicksGame": resp.ticks_game,
                        }), encoding="utf-8")
                    return
                time.sleep(0.01)

        t = threading.Thread(target=fake_listener)
        t.start()
        try:
            resp = self.tx.send("Probe", {"probeName": "shadow_lean"}, timeout_ms=5000)
        finally:
            stop.set()
            t.join()

        self.assertTrue(resp.ok)
        self.assertEqual(resp.result["value"], "0.42")
        # Both files cleaned up after a successful exchange.
        self.assertEqual(list(paths.requests_dir().glob("*.json")), [])
        self.assertEqual(list(paths.responses_dir().glob("*.json")), [])

    def test_send_times_out_and_removes_request(self):
        self._write_status()
        with self.assertRaises(transport.LiveTimeoutError):
            self.tx.send("Probe", {"probeName": "x"}, timeout_ms=200)
        # A timed-out request must not linger for the mod to pick up later.
        self.assertEqual(list(paths.requests_dir().glob("*.json")), [])


class ProtocolTests(unittest.TestCase):
    def test_request_json_is_pascal_case_and_stringifies_args(self):
        text = build_request_json(req_id="a", seq=3, action="SetTime",
                                  args={"hour": 13.5}, timeout_ms=15000)
        d = json.loads(text)
        self.assertEqual(d["Id"], "a")
        self.assertEqual(d["Seq"], 3)
        self.assertEqual(d["Action"], "SetTime")
        self.assertEqual(d["Args"]["hour"], "13.5")  # args coerced to strings

    def test_response_parses_case_insensitively(self):
        # camelCase (a hypothetical foreign writer) must still parse.
        resp = LiveResponse.from_json(
            '{"id":"z","seq":9,"ok":true,"action":"Probe","result":{"value":"1"},"ticksGame":5}')
        self.assertTrue(resp.ok)
        self.assertEqual(resp.result["value"], "1")
        self.assertEqual(resp.ticks_game, 5)

    def test_status_round_trips_through_dataclass(self):
        status = LiveStatus.from_json(
            '{"HarnessLoaded":true,"MapLoaded":true,"TicksGame":9,"DayOfYear":1,'
            '"HourFloat":6.5,"TimeSpeed":"Normal","InFlight":"abc","ProcessedSeq":2,"UpdatedAtTick":9}')
        self.assertEqual(status.hour_float, 6.5)
        self.assertEqual(status.in_flight, "abc")


if __name__ == "__main__":
    unittest.main()
