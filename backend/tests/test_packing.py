import random
import unittest

from app.packing import (
    BoxSpec,
    ManualContentsError,
    PackedBox,
    PackingSettings,
    Placement,
    Unit,
    _Packer,
    new_box,
    pack_in_chosen_boxes,
    pack_manual_contents,
    pack_manual_layout,
    move_unit_in_layout,
    support_check,
    pack_order,
    place_unit,
    simulate_box,
    verify_plan,
)

EXACT = PackingSettings(allowance_cm=0)


def item(sku="A-1", quantity=1, dims=(10, 10, 10), weight=0.5, **extra):
    return {"order_item_id": 1, "sku": sku, "name": sku, "quantity": quantity,
            "length_cm": dims[0], "width_cm": dims[1], "height_cm": dims[2], "weight_kg": weight,
            "rotation_allowed": 1, "fragile": 0, **extra}


def box(id=1, dims=(40, 30, 20), max_weight=10, empty=0.5, **extra):
    return {"id": id, "code": f"B{id}", "name": f"Box {id}", "length_cm": dims[0], "width_cm": dims[1],
            "height_cm": dims[2], "empty_weight_kg": empty, "max_weight_kg": max_weight, **extra}


class PackingTests(unittest.TestCase):
    def setUp(self):
        self.boxes = [box(1, (40, 30, 20), max_weight=10)]

    def test_packs_units_without_exceeding_weight(self):
        result = pack_order([item(quantity=4, dims=(20, 15, 10), weight=2)], self.boxes, settings=EXACT)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["box_count"], 1)
        self.assertLessEqual(result["boxes"][0]["gross_weight_kg"], 10)
        self.assertEqual(result["boxes"][0]["utilization"], 50.0)
        self.assertTrue(result["verification"]["passed"])

    def test_reports_item_that_does_not_fit(self):
        result = pack_order([item("BIG", dims=(80, 60, 50), weight=2)], self.boxes)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["unplaced"]), 1)


class ReferenceRulesTests(unittest.TestCase):
    """The rules adopted from the DHL calculator reference app (AUDIT_REPORT.md)."""

    def test_every_unit_is_fully_supported(self):
        # F1: the old three-slab split left units over empty space in about 3% of boxes.
        rng = random.Random(7)
        for trial in range(120):
            spec = BoxSpec(1, "B", "B", rng.choice([30, 35, 40]), rng.choice([20, 25, 30]), rng.choice([15, 20, 25]), 0.3, 25)
            kinds = [(rng.randint(4, 20), rng.randint(4, 15), rng.randint(3, 15)) for _ in range(rng.randint(1, 3))]
            units = [Unit(f"u{trial}-{i}", f"S{i % len(kinds)}", "S", *rng.choice(kinds), 0.2) for i in range(rng.randint(5, 40))]
            packed = simulate_box(spec, units, EXACT)
            issues = verify_plan([packed], [u for u in units if u.uid not in {p.unit.uid for p in packed.placements}], units, EXACT)
            self.assertEqual(issues, [], f"trial {trial}")

    def test_upright_units_may_still_turn_on_the_floor(self):
        # F6: a non-rotatable 30 x 10 x 10 unit only fits a 12 x 32 x 12 box turned 90 degrees.
        result = pack_order([item(dims=(30, 10, 10), rotation_allowed=0)], [box(1, (12, 32, 12))], settings=EXACT)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["boxes"][0]["placements"][0]["dimensions"], [10, 30, 10])

    def test_nothing_is_stacked_on_a_fragile_unit(self):
        # F7: the box fits two cubes on top of each other, but not on a fragile one.
        rows = [item(quantity=2, fragile=1, rotation_allowed=0)]
        result = pack_order(rows, [box(1, (10, 10, 20))], settings=EXACT)
        self.assertEqual(result["box_count"], 2)
        rows = [item(quantity=2, rotation_allowed=0)]
        self.assertEqual(pack_order(rows, [box(1, (10, 10, 20))], settings=EXACT)["box_count"], 1)

    def test_wall_allowance_reduces_the_usable_carton(self):
        # The engine still supports an allowance, but the app uses none: the default is 0 cm.
        rows = [item()]
        self.assertEqual(PackingSettings().allowance_cm, 0)
        self.assertEqual(pack_order(rows, [box(1, (10, 10, 10))])["status"], "complete")
        reserved = PackingSettings(allowance_cm=0.5)
        result = pack_order(rows, [box(1, (10, 10, 10))], settings=reserved)
        self.assertEqual(result["status"], "partial")
        fits = pack_order(rows, [box(1, (11, 11, 11))], settings=reserved)
        self.assertEqual(fits["boxes"][0]["placements"][0]["position"], [0.5, 0.5, 0.5])
        self.assertEqual(fits["boxes"][0]["usable_dimensions_cm"], [10, 10, 10])

    def test_workbook_capacities_limit_units_per_box(self):
        # F4: geometry fits 20 bottles, but the workbook says the box holds 14 of the family.
        rows = [item("BOTTLE", quantity=20, dims=(4, 4, 12), weight=0.085, capacity_family="50ml")]
        boxes = [box(1, (30, 20, 13), max_weight=20, capacities={"50ml": 14})]
        result = pack_order(rows, boxes, settings=EXACT)
        self.assertEqual(result["box_count"], 2)
        self.assertTrue(all(len(b["placements"]) <= 14 for b in result["boxes"]))
        without = pack_order(rows, boxes, settings=PackingSettings(allowance_cm=0, use_capacities=False))
        self.assertEqual(without["box_count"], 1)

    def test_family_members_share_one_capacity_pool(self):
        rows = [item("A", quantity=8, dims=(4, 4, 12), capacity_family="50ml"),
                dict(item("B", quantity=8, dims=(4, 4, 12), capacity_family="50ml"), order_item_id=2)]
        result = pack_order(rows, [box(1, (30, 20, 13), max_weight=20, capacities={"50ml": 14})], settings=EXACT)
        self.assertEqual(result["box_count"], 2)

    def test_verification_catches_an_overlap(self):
        # F2: an impossible layout is reported, not accepted.
        spec = BoxSpec(1, "B", "B", 20, 20, 20, 0.1, 10)
        packed = PackedBox(spec)
        a, b = Unit("a", "S", "S", 10, 10, 10, 1), Unit("b", "S", "S", 10, 10, 10, 1)
        self.assertTrue(place_unit(packed, a))
        packed.placements.append(Placement(b, 5, 5, 0, 10, 10, 10))
        packed.register(b)
        self.assertIn("Box 1: overlapping units", verify_plan([packed], [], [a, b]))

    def test_lowest_cost_comes_from_the_pattern_search(self):
        # F5: light cubes; two small boxes cost less than one large one in DHL volumetric weight.
        rows = [item(quantity=16, dims=(6, 6, 6), weight=0.05)]
        boxes = [box(1, (12, 12, 12), max_weight=20, empty=0.2), box(2, (30, 30, 30), max_weight=20, empty=0.2)]
        result = pack_order(rows, boxes, "lowest_dhl_cost", dhl_zone=1, settings=EXACT)
        self.assertEqual(result["box_count"], 2)
        self.assertTrue(result["search"]["complete"])
        self.assertTrue(result["verification"]["passed"])

    def test_imported_boxes_default_to_20_kg(self):
        # F8: the DHL calculator uses 20 kg per parcel.
        from app.extraction import DEFAULT_BOX_MAX_WEIGHT_KG
        self.assertEqual(DEFAULT_BOX_MAX_WEIGHT_KG, 20.0)

    def test_global_switch_keeps_every_product_upright(self):
        # A 30 x 10 x 10 unit only fits a 12 x 12 x 32 box standing on its end.
        rows, boxes = [item(dims=(30, 10, 10))], [box(1, (12, 12, 32))]
        self.assertEqual(pack_order(rows, boxes, settings=EXACT)["status"], "complete")
        upright = PackingSettings(allowance_cm=0, allow_on_side=False)
        self.assertEqual(pack_order(rows, boxes, settings=upright)["status"], "partial")

    def test_global_parcel_limit_overrides_heavier_cartons(self):
        # Five 5 kg units in a 25 kg carton: 20 kg per parcel forces a second box.
        rows, boxes = [item(quantity=4, weight=5)], [box(1, (40, 40, 40), max_weight=25, empty=0)]
        self.assertEqual(pack_order(rows, boxes, settings=PackingSettings(allowance_cm=0, max_parcel_kg=None))["box_count"], 1)
        rows = [item(quantity=5, weight=5)]
        result = pack_order(rows, boxes, settings=EXACT)
        self.assertEqual(result["box_count"], 2)
        self.assertTrue(all(b["gross_weight_kg"] <= 20 for b in result["boxes"]))
        self.assertEqual(result["boxes"][0]["max_weight_kg"], 20)



class ReferenceCapacityTests(unittest.TestCase):
    def _box(self, **extra):
        return {"id": 1, "code": "B", "name": "Box", "length_cm": 40, "width_cm": 40, "height_cm": 20,
                "empty_weight_kg": 0.3, "max_weight_kg": 25, "capacities": '{"50ml": 100}', **extra}

    def test_reference_counts_override_workbook_capacities(self):
        from app.packing import build_specs
        spec = build_specs([self._box(reference_50ml=12, reference_250ml=None)])[0]
        self.assertEqual(spec.capacities["50ml"], 12)
        self.assertNotIn("glide_250ml", spec.capacities)
        self.assertEqual(build_specs([self._box()])[0].capacities["50ml"], 100)

    def test_reference_count_caps_units_per_box(self):
        bottle = {"order_item_id": 1, "sku": "MO", "name": "50 ml", "quantity": 20, "length_cm": 3.6,
                  "width_cm": 3.6, "height_cm": 16.5, "weight_kg": 0.085, "capacity_family": "50ml"}
        result = pack_order([bottle], [self._box(reference_50ml=12)])
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["box_count"], 2)
        self.assertTrue(all(len(b["placements"]) <= 12 for b in result["boxes"]))

class BoxSelectionTests(unittest.TestCase):
    """Volume rule, joined support surfaces and the last-carton rescue."""

    def test_order_that_fits_by_volume_and_shape_goes_in_one_box(self):
        rows = [item("A", quantity=6, dims=(10, 10, 10)), item("B", quantity=2, dims=(20, 10, 5))]
        # 8 L of products and a 9 L box: the slabs lie across the tops of two cubes each.
        boxes = [box(1, (10, 10, 10)), box(2, (30, 20, 15), max_weight=20)]
        result = pack_order(rows, boxes, "fewest_boxes", settings=EXACT)
        self.assertEqual([b["box_code"] for b in result["boxes"]], ["B2"])
        self.assertTrue(result["verification"]["passed"])

    def test_neighbouring_tops_of_the_same_height_form_one_shelf(self):
        spec = BoxSpec(1, "B", "B", 20, 10, 15, 0, 20)
        packed = new_box(spec, EXACT)
        cube = lambda uid: Unit(uid, "C", "C", 10, 10, 10, 0.1)  # noqa: E731
        self.assertTrue(place_unit(packed, cube("c1")))
        self.assertTrue(place_unit(packed, cube("c2")))
        slab = Unit("s", "S", "S", 20, 10, 5, 0.1, rotation_allowed=False)
        self.assertTrue(place_unit(packed, slab))  # rests on both cubes at once
        self.assertEqual(verify_plan([packed], [], [p.unit for p in packed.placements], EXACT), [])

    def test_last_box_units_move_into_the_gaps_of_the_others(self):
        spec = BoxSpec(1, "B", "B", 20, 10, 10, 0, 20)
        a, b = new_box(spec, EXACT), new_box(spec, EXACT)
        place_unit(a, Unit("u1", "C", "C", 10, 10, 10, 0.1))
        place_unit(b, Unit("u2", "C", "C", 10, 10, 10, 0.1))
        plan = _Packer([spec], EXACT).absorb_emptiest([a, b])
        self.assertEqual(len(plan), 1)
        self.assertEqual(len(plan[0].placements), 2)
        self.assertEqual(verify_plan(plan, [], [Unit("u1", "C", "C", 10, 10, 10, 0.1), Unit("u2", "C", "C", 10, 10, 10, 0.1)], EXACT), [])

    def test_extra_boxes_come_with_the_volume_reason(self):
        result = pack_order([item(quantity=12, dims=(10, 10, 10))], [box(1, (20, 20, 20), max_weight=20)], settings=EXACT)
        self.assertEqual(result["box_count"], 2)
        reasons = [s["detail"] for s in result["suggestions"] if s["title"] == "Why more than one box"]
        self.assertEqual(len(reasons), 1)
        self.assertIn("at least 2 boxes are needed by volume", reasons[0])


class ManualContentsTests(unittest.TestCase):
    rows = [item("A", quantity=4, dims=(10, 10, 10), weight=1), item("B", quantity=2, dims=(10, 10, 10), weight=1)]
    boxes = [box(1, (20, 20, 10), max_weight=20), box(2, (20, 10, 10), max_weight=20)]

    def test_each_box_holds_exactly_the_chosen_contents(self):
        manual = [{"box_type_id": 1, "items": {"A": 3, "B": 1}}, {"box_type_id": 2, "items": {"A": 1, "B": 1}}]
        result = pack_manual_contents(self.rows, self.boxes, manual, settings=EXACT)
        self.assertEqual([b["box_code"] for b in result["boxes"]], ["B1", "B2"])
        self.assertEqual({i["sku"]: i["quantity"] for i in result["boxes"][0]["items"]}, {"A": 3, "B": 1})
        self.assertEqual(result["manual_contents"][1], {"box_type_id": 2, "items": {"A": 1, "B": 1}})
        self.assertTrue(result["verification"]["passed"])

    def test_a_box_without_type_gets_the_smallest_that_holds_it(self):
        manual = [{"box_type_id": 1, "items": {"A": 4}}, {"box_type_id": None, "items": {"B": 2}}]
        result = pack_manual_contents(self.rows, self.boxes, manual, settings=EXACT)
        self.assertEqual(result["boxes"][1]["box_code"], "B2")

    def test_contents_that_do_not_fit_are_rejected_with_the_reason(self):
        with self.assertRaises(ManualContentsError) as error:
            pack_manual_contents(self.rows, self.boxes, [{"box_type_id": 2, "items": {"A": 4, "B": 2}}], settings=EXACT)
        self.assertIn("Box 1 (B2)", str(error.exception))
        heavy = [item("A", quantity=4, dims=(10, 10, 10), weight=6)]
        with self.assertRaises(ManualContentsError) as error:
            pack_manual_contents(heavy, self.boxes, [{"box_type_id": 1, "items": {"A": 4}}], settings=EXACT)
        self.assertIn("over the 20 kg limit", str(error.exception))

    def test_every_unit_must_be_in_a_box(self):
        with self.assertRaises(ManualContentsError) as error:
            pack_manual_contents(self.rows, self.boxes, [{"box_type_id": 1, "items": {"A": 4}}], settings=EXACT)
        self.assertIn("2 × B are not in any box", str(error.exception))


class ManualLayoutTests(unittest.TestCase):
    rows = [item("A", quantity=2, dims=(10, 10, 10), weight=1), item("F", quantity=1, dims=(10, 10, 10), weight=1, fragile=1)]
    boxes = [box(1, (20, 10, 20), max_weight=20), box(2, (10, 10, 10), max_weight=20)]

    def layout(self, *boxes):
        return [{"box_type_id": type_id, "placements": [{"sku": sku, "position": list(pos), "dimensions": [10, 10, 10]}
                                                         for sku, pos in units]} for type_id, units in boxes]

    def test_units_stay_where_they_were_placed(self):
        layout = self.layout((1, [("A", (0, 0, 0)), ("A", (0, 0, 10)), ("F", (10, 0, 0))]))
        result = pack_manual_layout(self.rows, self.boxes, layout)
        self.assertEqual([p["position"] for p in result["boxes"][0]["placements"]], [[0, 0, 0], [0, 0, 10], [10, 0, 0]])
        self.assertEqual(result["boxes"][0]["free_spaces"], [])
        self.assertEqual(result["manual_layout"][0]["placements"][1]["position"], [0, 0, 10])
        self.assertTrue(result["verification"]["passed"])

    def test_a_unit_can_go_to_another_box(self):
        layout = self.layout((1, [("A", (0, 0, 0)), ("F", (10, 0, 0))]), (2, [("A", (0, 0, 0))]))
        result = pack_manual_layout(self.rows, self.boxes, layout)
        self.assertEqual([b["box_code"] for b in result["boxes"]], ["B1", "B2"])

    def test_invalid_layouts_name_the_units(self):
        cases = {
            "overlaps": [("A", (0, 0, 0)), ("A", (5, 0, 0)), ("F", (10, 0, 10))],
            "sticks out": [("A", (0, 0, 0)), ("A", (15, 0, 0)), ("F", (0, 0, 10))],
            "rests on the units below": [("A", (0, 0, 0)), ("A", (10, 0, 5)), ("F", (0, 0, 10))],
            "which is fragile": [("F", (0, 0, 0)), ("A", (0, 0, 10)), ("A", (10, 0, 0))],
        }
        for expected, units in cases.items():
            with self.subTest(expected), self.assertRaises(ManualContentsError) as error:
                pack_manual_layout(self.rows, self.boxes, self.layout((1, units)))
            self.assertIn(expected, str(error.exception))
        with self.assertRaises(ManualContentsError) as error:
            pack_manual_layout(self.rows, self.boxes, self.layout((1, [("A", (0, 0, 0)), ("F", (10, 0, 0))])))
        self.assertIn("1 × A is not in any box", str(error.exception))

    def test_a_unit_may_overhang_when_most_of_it_rests_on_the_units_below(self):
        rows = [item("A", quantity=2, dims=(10, 10, 10), weight=1)]
        # 50 % of the upper cube rests on the lower one: allowed.
        result = pack_manual_layout(rows, self.boxes, self.layout((1, [("A", (0, 0, 0)), ("A", (5, 0, 10))])))
        self.assertEqual(result["boxes"][0]["placements"][1]["position"], [5, 0, 10])
        # 30 %: below the 40 % minimum.
        with self.assertRaises(ManualContentsError) as error:
            pack_manual_layout(rows, self.boxes, self.layout((1, [("A", (0, 0, 0)), ("A", (7, 0, 10))])))
        self.assertIn("less than 40%", str(error.exception))
        # The engine itself keeps stacking with full support.
        self.assertEqual(PackingSettings().manual_min_support, 0.4)

    def test_the_centre_must_be_over_the_units_below(self):
        unit = Unit("u", "A", "A", 10, 10, 10, 1)
        below = [Placement(unit, 0, 0, 0, 4, 10, 10)]
        top = Placement(unit, 0, 0, 10, 10, 10, 10)
        # 40 % rests on a strip on one side: the centre (x = 5) is past its edge (x = 4).
        self.assertEqual(support_check(top, below + [top], 0, 0.3), ("centre", None))
        # Two strips at both ends hold the centre between them.
        both = below + [Placement(unit, 6, 0, 0, 4, 10, 10)]
        self.assertIsNone(support_check(top, both + [top], 0, 0.6))
        self.assertEqual(support_check(top, both + [top], 0, 1.0), ("area", None))

    def test_editing_contents_keeps_a_layout_arranged_by_hand(self):
        rows = [item("A", quantity=3, dims=(10, 10, 10), weight=1)]
        before = self.layout((1, [("A", (10, 0, 0)), ("A", (10, 0, 10))]), (2, [("A", (0, 0, 0))]))
        manual = [{"box_type_id": 1, "items": {"A": 3}}, {"box_type_id": 2, "items": {}}]
        result = pack_manual_contents(rows, self.boxes, manual, previous=before)
        positions = [p["position"] for p in result["boxes"][0]["placements"]]
        # The two units already there stay put; the added one goes in the free gap.
        self.assertEqual(positions, [[10, 0, 0], [10, 0, 10], [0, 0, 0]])
        self.assertEqual(result["manual_layout"][0]["placements"][2]["position"], [0, 0, 0])
        # Without the previous layout the box is packed from scratch, as before.
        self.assertNotIn("manual_layout", pack_manual_contents(rows, self.boxes, manual))

    def test_a_product_that_must_stay_upright_cannot_be_laid_down(self):
        rows = [item("U", dims=(4, 4, 12), rotation_allowed=0)]
        layout = [{"box_type_id": 1, "placements": [{"sku": "U", "position": [0, 0, 0], "dimensions": [12, 4, 4]}]}]
        with self.assertRaises(ManualContentsError) as error:
            pack_manual_layout(rows, self.boxes, layout)
        self.assertIn("may not be packed", str(error.exception))

    def test_move_to_another_box_finds_the_first_gap(self):
        layout = self.layout((1, [("A", (0, 0, 0)), ("F", (10, 0, 0))]), (2, [("A", (0, 0, 0))]))
        # Box 2 is full: no gap for another unit.
        with self.assertRaises(ManualContentsError) as error:
            move_unit_in_layout(self.rows, self.boxes, layout, 0, 0, 1)
        self.assertIn("no free gap", str(error.exception))
        # Back into box 1: it goes on top of A (not on the fragile F).
        moved = move_unit_in_layout(self.rows, self.boxes, layout, 1, 0, 0)
        self.assertEqual((moved["box"], moved["position"]), (0, [0, 0, 10]))
        fresh = move_unit_in_layout(self.rows, self.boxes, layout, 0, 1, None)
        self.assertEqual((fresh["box"], fresh["box_code"], fresh["position"]), (2, "B2", [0, 0, 0]))


if __name__ == "__main__":
    unittest.main()


class ChosenBoxesTests(unittest.TestCase):
    """Changing the box type of one carton repacks the order in the chosen cartons."""

    def setUp(self):
        # S holds 4 units of 10 cm, M holds 12, L holds 24.
        self.boxes = [box(1, (20, 20, 10), max_weight=50), box(2, (30, 20, 20), max_weight=50),
                      box(3, (40, 30, 20), max_weight=50)]
        self.items = [item(quantity=16, weight=0.2)]

    def packed_units(self, result):
        return sum(len(entry["placements"]) for entry in result["boxes"])

    def test_a_larger_chosen_box_absorbs_the_others_and_empty_boxes_are_removed(self):
        result = pack_in_chosen_boxes(self.items, self.boxes, [1, 3], settings=EXACT)  # box 2 changed to L
        self.assertEqual(result["status"], "complete")
        self.assertEqual([entry["box_type_id"] for entry in result["boxes"]], [3])
        self.assertEqual(result["box_choice"]["removed"], [{"position": 1, "code": "B1"}])
        self.assertEqual(result["box_choice"]["added"], [])
        self.assertTrue(result["verification"]["passed"])

    def test_a_smaller_chosen_box_moves_the_overflow_to_the_other_chosen_boxes(self):
        result = pack_in_chosen_boxes(self.items, self.boxes, [2, 1], settings=EXACT)  # 12 + 4 = 16
        self.assertEqual(result["status"], "complete")
        self.assertEqual([entry["box_type_id"] for entry in result["boxes"]], [2, 1])
        self.assertEqual(self.packed_units(result), 16)
        self.assertTrue(result["verification"]["passed"])

    def test_what_the_chosen_boxes_cannot_hold_goes_into_extra_boxes(self):
        result = pack_in_chosen_boxes(self.items, self.boxes, [1, 1], settings=EXACT)  # 8 of 16 fit
        self.assertEqual(result["status"], "complete")
        self.assertEqual(self.packed_units(result), 16)
        self.assertEqual(len(result["box_choice"]["added"]), 1)
        self.assertEqual([entry["box_type_id"] for entry in result["boxes"]][:2], [1, 1])
        self.assertTrue(result["verification"]["passed"])

    def test_a_box_too_small_for_any_product_is_dropped(self):
        boxes = self.boxes + [box(9, (5, 5, 5), max_weight=50)]
        result = pack_in_chosen_boxes(self.items, boxes, [3, 9], settings=EXACT)
        self.assertEqual([entry["box_type_id"] for entry in result["boxes"]], [3])
        self.assertEqual(result["box_choice"]["removed"], [{"position": 2, "code": "B9"}])

    def test_unknown_box_types_are_rejected(self):
        with self.assertRaises(ValueError):
            pack_in_chosen_boxes(self.items, self.boxes, [1, 99], settings=EXACT)
