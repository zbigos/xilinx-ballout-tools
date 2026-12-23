"""Transceiver blocks: lanes, reference clocks and rules."""
import pytest

from ballout.checks import check
from ballout.planner import plan
from helpers import KU, design_from, rules


def test_gt_rules(tmp_path):
    d = design_from(tmp_path, [dict(name="gt", kind="gt", lanes=8, quad=224)], part=KU)
    p = plan(d)
    assert check(d, p) == []
    gt = d.package.gt
    far = gt[227].refclk[0]
    assert "GT_REFCLK_REACH" in rules(d, p | {"gt_refclk_p": far["p"].ball, "gt_refclk_n": far["n"].ball})
    assert "GT_LANE_SPLIT" in rules(d, p | {f"gt_{l}[{i}]": p[f"gt_{l}[{1 - i}]"] for l in ("txp", "txn") for i in (0, 1)})
    assert "GT_PIN" in rules(d, p | {"gt_txp[0]": p["gt_txn[0]"], "gt_txn[0]": p["gt_txp[0]"]})
    assert "GT_REFCLK_PIN" in rules(d, p | {"gt_refclk_p": p["gt_refclk_n"], "gt_refclk_n": p["gt_refclk_p"]})


def test_gt_refclk_halves_must_be_one_pair(tmp_path):
    d = design_from(tmp_path, [dict(name="gt", kind="gt", lanes=4, quad=224, refclk="224.0")], part=KU)
    other = d.package.gt[224].refclk[1]["n"].ball
    assert "DIFF_PAIR" in rules(d, plan(d) | {"gt_refclk_n": other})


def test_gt_shared_refclk_and_lane_order(tmp_path):
    d = design_from(tmp_path, [dict(name="a", kind="gt", lanes=2, channels=["216.3", "216.2"], refclk="216.1"),
                               dict(name="b", kind="gt", lanes=2, share_refclk="a")])
    p = plan(d)
    assert check(d, p) == [] and p["a_txp[0]"] == "D7" and p["a_refclk_p"] == "F10" and "b_refclk_p" not in p


@pytest.mark.parametrize("lock", [dict(refclk="227.0"), dict(pins={"gt_refclk_p": "P6"})], ids=["option", "lock"])
def test_lanes_go_where_a_fixed_refclk_reaches(tmp_path, lock):
    block = dict(name="gt", kind="gt", lanes=4) | {k: v for k, v in lock.items() if k == "refclk"}
    d = design_from(tmp_path, [block], part=KU, pins=lock.get("pins", {}))
    p = plan(d)
    assert check(d, p) == [] and d.package.by_ball[p["gt_refclk_p"]].bank == 227


@pytest.mark.parametrize("owner_quad", [224, 227])
def test_borrowed_refclk_reaches_the_lanes_in_any_spec_order(tmp_path, owner_quad):
    owner = dict(name="a", kind="gt", lanes=4, quad=owner_quad)
    borrower = dict(name="b", kind="gt", lanes=8, share_refclk="a")
    for blocks in ([owner, borrower], [borrower, owner]):
        d = design_from(tmp_path, blocks, part=KU)
        assert check(d, plan(d)) == []


@pytest.mark.parametrize("owner", [
    dict(name="a", kind="gt", lanes=1, refclk="none"),
    dict(name="a", kind="gpio", std="LVCMOS33", signals={"led": 1}),
])
def test_borrowed_refclk_must_exist(tmp_path, owner):
    with pytest.raises(ValueError, match="with its own reference clock"):
        design_from(tmp_path, [owner, dict(name="b", kind="gt", lanes=1, share_refclk="a")])
