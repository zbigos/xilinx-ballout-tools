"""What the planner does for every design: locks, --keep, placement order and bank supplies."""
import re

import pytest

from ballout.checks import check
from ballout.model import PlanError
from ballout.planner import plan
from helpers import DDR3, KU, ROOT, RX, design_from


def test_blocks_tied_to_a_bank_go_before_loose_ones(tmp_path):
    loose = RX | dict(name="loose", lanes=16, edge="right")
    tied = RX | dict(name="tied", lanes=16, bank=16)
    for blocks in ([loose, tied], [tied, loose]):
        d = design_from(tmp_path, blocks)
        assert check(d, plan(d)) == []


def test_a_new_lock_overrides_both_halves_of_a_kept_pair(tmp_path):
    first = plan(design_from(tmp_path, [RX | dict(bank=16)]))
    assert first["rx_p[0]"] != "F13"
    d = design_from(tmp_path, [RX | dict(bank=16)], pins={"rx_p[0]": "F13"})
    second = plan(d, keep=first)
    assert second["rx_n[0]"] == "F14" and check(d, second) == []


def test_vcco_is_respected_when_planning(tmp_path):
    d = design_from(tmp_path, [RX | dict(diff_term=True)], vcco={13: 3.3, 14: 3.3, 15: 3.3, 34: 1.35, 35: 1.35})
    assert d.package.by_ball[plan(d)["rx_clk_p"]].bank == 16
    d = design_from(tmp_path, [RX | dict(diff_term=True)], vcco={b: 3.3 for b in (13, 14, 15, 16, 34, 35)})
    with pytest.raises(PlanError, match="no bank"): plan(d)


def test_planner_keeps_lvds_outputs_off_hd_banks(tmp_path):
    source = (ROOT / f"parts/{KU}pkg.txt").read_text()
    hd_part = tmp_path / "xcku5pffva1156pkg.txt"
    hd_part.write_text(re.sub(r"(?m)^(\S+ +IO_\S+_64 .*) HR ", r"\1 HD ", source).replace(KU, "xcku5pffva1156"))
    out = dict(name="g", kind="gpio", std="LVDS_25", banks=[64], signals={"a": {"diff": True, "dir": "out"}})
    d = design_from(tmp_path, [out], part=str(hd_part))
    assert d.package.bank_type(64) == "HD"
    with pytest.raises(PlanError, match="no free LVDS_25 pair"):
        plan(d)


def test_keep_moves_nothing(tmp_path):
    d = design_from(tmp_path, [DDR3])
    first = plan(d)
    d = design_from(tmp_path, [DDR3, RX])
    second = plan(d, keep=first)
    assert {k: second[k] for k in first} == first and check(d, second) == []


def test_half_locked_pairs_and_lanes_are_completed(tmp_path):
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=2)], pins={"rx_n[2]": "K22", "gt_rxn[1]": "A8"})
    p = plan(d)
    assert check(d, p) == [] and p["rx_p[2]"] == "K21" and p["gt_txp[1]"] == "B4"


@pytest.mark.parametrize("pins", [
    {"gt_txp[0]": "D8", "gt_txn[0]": "A3"},
    {"rx_p[0]": "D8", "rx_n[0]": "A3", "rx_p[1]": "F13"},
], ids=["gt", "ioserdes"])
def test_locks_on_power_balls_are_refused(tmp_path, pins):
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=1)], pins=pins)
    assert d.package.by_ball["D8"].func == "GND"
    with pytest.raises(PlanError, match=r"\(GND\), which cannot carry it"):
        plan(d)
