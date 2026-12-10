"""Decision 8 (round 3): collect lets lend-probe start the next punch round only after lend-guest saw the last round's
generation. Both sessions are TEST DOUBLEs of lendqa.collect.Session; nothing runs."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lendqa.collectors import memory  # noqa: E402


class ScriptedSession:
    """TEST DOUBLE of lendqa.collect.Session: expect() consumes scripted output lines, send() records input lines."""

    def __init__(self, lines: list[str]):
        self.lines, self.sent = list(lines), []

    def expect(self, pattern: str, timeout: float = 120) -> str | None:
        while self.lines:
            line = self.lines.pop(0)
            if re.search(pattern, line):
                return line
        return None

    def send(self, line: str) -> None:
        self.sent.append(line)


class RoundsRelay(unittest.TestCase):
    def test_resident_after_guest_saw_generation(self):
        probe = ScriptedSession(["ROUND name=h i=0 gen=2 elapsed_ns=210000", "AWAIT name=h gen=2",
                                 "ROUND name=h i=1 gen=3 elapsed_ns=190000", "ROUNDS name=h done=2 max_ns=210000 result=ok"])
        guest = ScriptedSession(["OBS thread=0 cpu=0 page=63 gen=1 seq=40", "OBS thread=1 cpu=1 page=64 gen=2 seq=41"])
        result = memory.relay_refaults(probe, guest, "ROUNDS|HELPER")
        self.assertEqual(result, "ROUNDS name=h done=2 max_ns=210000 result=ok")
        self.assertEqual(probe.sent, ["resident 2"])

    def test_no_refault_stops_collection(self):
        probe = ScriptedSession(["AWAIT name=h gen=2"])
        guest = ScriptedSession(["OBS thread=0 cpu=0 page=63 gen=1 seq=40"])
        with self.assertRaises(SystemExit):
            memory.relay_refaults(probe, guest, "ROUNDS|HELPER")
        self.assertEqual(probe.sent, [])


if __name__ == "__main__":
    unittest.main()
