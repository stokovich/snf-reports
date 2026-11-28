"""The exchange split (All / MOR / HUB): fio_report.exchange_region and the planet ids of the sheet members.

python -m unittest discover -s tests -v          (from the repo folder)
A real jump map is used when SNF_SYSTEMS points to a FIO /systemstars dump; without it that test is skipped.
The sheet test reads a local snapshot of the corp sheet: _local/<member>/{bases,outputs,helper}.csv + recipes.json
(the member's name is the folder's name - it is never written in the code of this public repo).
"""
import csv
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fio_report  # noqa: E402
import sheet_members  # noqa: E402


def system(sid, nat, links):
    return {"SystemId": sid, "NaturalId": nat, "PositionX": 0, "PositionY": 0, "PositionZ": 0,
            "Connections": [{"ConnectingId": l} for l in links]}


# a line MOR - A - B - HUB, C hangs off B, T is two jumps from both (via X next to MOR, Y next to HUB),
# Z is not connected at all
SYSTEMS = [
    system("m", "OT-580", ["a", "x"]), system("a", "AA-001", ["m", "b"]),
    system("b", "BB-002", ["a", "h", "c"]), system("h", "TD-203", ["b", "y"]),
    system("c", "CC-003", ["b"]),
    system("x", "XX-004", ["m", "t"]), system("y", "YY-005", ["h", "t"]), system("t", "TT-006", ["x", "y"]),
    system("z", "ZZ-007", []),
]


class Region(unittest.TestCase):
    def setUp(self):
        self.r = fio_report.exchange_region(SYSTEMS)

    def test_the_exchanges_themselves(self):
        self.assertEqual(self.r("OT-580b"), "MOR")
        self.assertEqual(self.r("TD-203d"), "HUB")

    def test_fewer_jumps_wins(self):
        self.assertEqual(self.r("AA-001a"), "MOR")   # 1 jump from MOR, 2 from HUB
        self.assertEqual(self.r("BB-002c"), "HUB")   # 2 from MOR, 1 from HUB
        self.assertEqual(self.r("CC-003a"), "HUB")   # 3 from MOR, 2 from HUB

    def test_equal_jumps_is_mor(self):
        # the rule Stokich accepted: fewer jumps to HUB -> HUB, otherwise MOR (the distance in parsecs does not count)
        self.assertEqual(self.r("TT-006a"), "MOR")
        far = [dict(s, PositionX=1000) if s["SystemId"] == "t" else s for s in SYSTEMS]
        self.assertEqual(fio_report.exchange_region(far)("TT-006a"), "MOR")

    def test_everything_else_is_mor(self):
        self.assertEqual(self.r("ZZ-007a"), "MOR")      # not reached by the jump map
        self.assertEqual(self.r("QQ-999a"), "MOR")      # a system FIO does not know
        self.assertEqual(self.r("Montem"), "MOR")       # a name, not an id
        self.assertEqual(self.r(None), "MOR")
        self.assertEqual(self.r(""), "MOR")
        self.assertEqual(self.r(" TD-203d "), "HUB")    # spaces around the id (the sheet)

    def test_unread_ids_are_counted(self):
        r = fio_report.exchange_region(SYSTEMS)
        for p in ("OT-580b", "ZZ-007a", "TD-203d"):
            r(p)
        self.assertEqual(r.unread, 0)                   # known systems, reached or not
        for p in ("QQ-999a", "Montem", None, ""):
            r(p)
        self.assertEqual(r.unread, 4)

    def test_no_exchange_system_stops_the_build(self):
        with self.assertRaises(SystemExit):
            fio_report.exchange_region([s for s in SYSTEMS if s["NaturalId"] != "TD-203"])


@unittest.skipUnless(os.environ.get("SNF_SYSTEMS"), "SNF_SYSTEMS (a FIO /systemstars dump) not given")
class RealMap(unittest.TestCase):
    """The split Stokich accepted on 28.11.2026."""

    def test_known_planets(self):
        with open(os.environ["SNF_SYSTEMS"], encoding="utf-8") as f:
            r = fio_report.exchange_region(json.load(f))
        hub = ["TD-203d", "TD-260b", "TD-152b", "WC-702b", "PG-899b", "PG-027b", "QV-164c", "OT-627b", "OT-364c", "PB-673f"]
        # GC-474 and GC-645: equal jumps, nearer to HUB in parsecs - MOR by the accepted rule (the audit, 28.11)
        mor = ["OT-580b", "YI-705b", "YI-715b", "YI-280d", "VH-331i", "ZV-307d", "KI-401b", "WX-031a", "QQ-082b",
               "GC-474a", "GC-645a"]
        self.assertEqual({p: r(p) for p in hub}, {p: "HUB" for p in hub})
        self.assertEqual({p: r(p) for p in mor}, {p: "MOR" for p in mor})


def sheet_snapshots():
    base = os.path.join(ROOT, "_local")
    if not os.path.isdir(base):
        return []
    return [d for d in sorted(os.listdir(base)) if os.path.isfile(os.path.join(base, d, "bases.csv"))]


class SheetIds(unittest.TestCase):
    """Every base of a sheet member carries the planet id the split needs."""

    @unittest.skipUnless(sheet_snapshots(), "no local snapshot of the corp sheet")
    def test_every_base_has_its_planet(self):
        files = {"helper": "helper.csv", "outputs": "outputs.csv", "bases": "bases.csv"}
        gid = {v: k for k, v in sheet_members.TABS.items()}
        old = sheet_members.fetch_tab
        for member in sheet_snapshots():
            snap = os.path.join(ROOT, "_local", member)

            def fetch(sid, g, snap=snap):
                with open(os.path.join(snap, files[gid[g]]), encoding="utf-8") as f:
                    return list(csv.reader(f))
            sheet_members.fetch_tab = fetch
            try:
                with open(os.path.join(snap, "recipes.json"), encoding="utf-8") as f:
                    recipes = json.load(f)
                d = sheet_members.members_from_sheet("x", [member], recipes, {}, {}, lambda n: n)[member]
            finally:
                sheet_members.fetch_tab = old
            self.assertTrue(d["sites"])
            self.assertEqual(set(d["pids"]), set(d["sites"]))
            bad = {b: p for b, p in d["pids"].items() if not re.match(r"^[A-Z]{2}-\d{3}[a-z]$", p)}
            self.assertEqual(bad, {})


if __name__ == "__main__":
    unittest.main()
