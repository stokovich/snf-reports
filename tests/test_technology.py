"""The Technology filter: the expertise of the buildings that take a material in or give it out.

python -m unittest discover -s tests -v          (from the repo folder)
Synthetic FIO lines and recipes only - no data of the group.
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fio_report  # noqa: E402
import sheet_members  # noqa: E402

BUILDINGS = {"SME": {"Ticker": "SME", "Expertise": "METALLURGY"},
             "PP1": {"Ticker": "PP1", "Expertise": "CONSTRUCTION"},
             "FP": {"Ticker": "FP", "Expertise": "FOOD_INDUSTRIES"},
             "HB1": {"Ticker": "HB1", "Expertise": None}}


def order(recipe, ins, outs, started=False, recurring=False):
    return {"StandardRecipeName": recipe, "StartedEpochMs": 1 if started else None, "Recurring": recurring,
            "DurationMs": 86400000, "Inputs": [{"MaterialTicker": t, "MaterialAmount": 1} for t in ins],
            "Outputs": [{"MaterialTicker": t, "MaterialAmount": 1} for t in outs]}


def line(*orders):
    return {"SiteId": "s1", "Capacity": 1, "Orders": list(orders)}


class Technology(unittest.TestCase):
    def test_inputs_and_outputs_get_the_building(self):
        b = fio_report.production_buildings([line(order("SME:3xFEO-1xC=>2xFE", ["FEO", "C"], ["FE"])),
                                             line(order("PP1:1xFE-2xLST=>2xBSE", ["FE", "LST"], ["BSE"]))])
        self.assertEqual(b, {"FEO": {"SME"}, "C": {"SME"}, "FE": {"SME", "PP1"}, "LST": {"PP1"}, "BSE": {"PP1"}})
        tech = fio_report.material_tech(b, BUILDINGS)
        self.assertEqual(tech["FE"], ["CONSTRUCTION", "METALLURGY"])
        self.assertEqual(tech["FEO"], ["METALLURGY"])

    def test_only_the_orders_the_burn_counts(self):
        # a started order is not counted by the burn - neither its building
        b = fio_report.production_buildings([line(order("SME:=>FE", ["FEO"], ["FE"], started=True),
                                                  order("PP1:=>BSE", ["LST"], ["BSE"]))])
        self.assertNotIn("FEO", b)
        self.assertEqual(b["BSE"], {"PP1"})
        # with any recurring order of the member, only the recurring ones
        b = fio_report.production_buildings([line(order("SME:=>FE", ["FEO"], ["FE"])),
                                             line(order("FP:=>RAT", ["GRN"], ["RAT"], recurring=True))])
        self.assertEqual(set(b), {"GRN", "RAT"})

    def test_no_expertise_no_technology(self):
        tech = fio_report.material_tech({"DW": {"HB1"}, "X": {"??"}, "FE": {"SME", "HB1"}}, BUILDINGS)
        self.assertEqual(tech, {"FE": ["METALLURGY"]})

    def test_workforce_only_gets_the_game_maker(self):
        # PWO: nobody in the group makes or uses it in a line - the expertise of the building that makes it in the
        # game; FE has its own from the group, the game's maker does not add to it; an ore has no maker - none
        bl = dict(BUILDINGS, BMP={"Ticker": "BMP", "Expertise": "MANUFACTURING",
                                  "Recipes": [{"Outputs": [{"CommodityTicker": "PWO", "Amount": 1}]}]},
                  SM2={"Ticker": "SM2", "Expertise": "CHEMISTRY",
                       "Recipes": [{"Outputs": [{"CommodityTicker": "FE", "Amount": 1}]}]})
        tech = fio_report.material_tech({"FE": {"SME"}}, bl, ["FE", "PWO", "FEO"])
        self.assertEqual(tech, {"FE": ["METALLURGY"], "PWO": ["MANUFACTURING"]})

    def test_burn_unchanged(self):
        lines = [line(order("SME:=>FE", ["FEO"], ["FE"]), order("SME:=>FE", ["FEO"], ["FE"], started=True))]
        self.assertEqual(fio_report.production_burn(lines, []), {"s1": {"FEO": {"in": 1.0, "out": 0.0, "wf": 0.0},
                                                                        "FE": {"in": 0.0, "out": 1.0, "wf": 0.0}}})

    def test_sheet_member_buildings(self):
        recipes = [{"BuildingTicker": "FP", "Inputs": [{"Ticker": "GRN", "Amount": 4}],
                    "Outputs": [{"Ticker": "RAT", "Amount": 10}], "TimeMs": 86400000}]
        tabs = {"outputs": [["u", "pid", "mat", "amt"], ["Someone", "AB-123a", "RAT", "10"]],
                "bases": [["u", "name", "", "", "Buildings FP"], ["Someone", "Base", "", "", "1", "AB-123a"]],
                "helper": [["h"] * 13, ["Someone", "", "FP-RAT", "", "", "AB-123a", "", "", "", "", "", "", "1"]]}
        with mock.patch.object(sheet_members, "fetch_tab", side_effect=lambda sid, gid: tabs[
                {v: k for k, v in sheet_members.TABS.items()}[gid]]):
            res = sheet_members.members_from_sheet("x", ["Someone"], recipes, {"FP": {}}, {}, lambda n: n)
        self.assertEqual(res["Someone"]["unmatched"], [])
        self.assertEqual(res["Someone"]["bld"], {"GRN": {"FP"}, "RAT": {"FP"}})

    def test_sheet_member_extraction(self):
        # an extractor has no recipe - its output (outputs tab) still gets the building (audit PU-SNF-TECH, remark 1);
        # a key whose material the base does not give out adds nothing
        tabs = {"outputs": [["u", "pid", "mat", "amt"], ["Someone", "AB-123a", "LIO", "442.9"]],
                "bases": [["u", "name", "", "", "Buildings EXT"], ["Someone", "Base", "", "", "1", "AB-123a"]],
                "helper": [["h"] * 13, ["Someone", "", "EXT-LIO", "", "", "AB-123a", "", "", "", "", "", "", "0"],
                           ["Someone", "", "RIG-H2O", "", "", "AB-123a", "", "", "", "", "", "", "0"]]}
        with mock.patch.object(sheet_members, "fetch_tab", side_effect=lambda sid, gid: tabs[
                {v: k for k, v in sheet_members.TABS.items()}[gid]]):
            res = sheet_members.members_from_sheet("x", ["Someone"], [], {"EXT": {}}, {}, lambda n: n)
        self.assertEqual(res["Someone"]["bld"], {"LIO": {"EXT"}})
        self.assertEqual(res["Someone"]["unmatched"], [])
        self.assertEqual(fio_report.material_tech(res["Someone"]["bld"], {"EXT": {"Expertise": "RESOURCE_EXTRACTION"}}),
                         {"LIO": ["RESOURCE_EXTRACTION"]})

    def test_order_without_recipe_name_uses_the_line_type(self):
        ln = line(order("", ["H2O"], ["GRN"]))
        ln["Type"] = "farm"
        self.assertEqual(fio_report.production_buildings([ln], {"farm": "FRM"}), {"H2O": {"FRM"}, "GRN": {"FRM"}})
        self.assertEqual(fio_report.production_buildings([ln]), {})


if __name__ == "__main__":
    unittest.main()
