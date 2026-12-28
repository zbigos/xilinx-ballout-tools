"""DRAM blocks: planning, options and rules."""
import pytest

from ballout import spec
from ballout.checks import check
from ballout.model import PlanError
from ballout.planner import plan
from helpers import DDR3, DDR4, KU, ROOT, design_from, lanes_of, rules


def test_address_in_a_data_lane(tmp_path):
    d = design_from(tmp_path, [DDR3 | dict(addr_bank=34, addr_lanes=[0, 1, 2], byte_lanes=["34.T3", "35.T0"])])
    p = plan(d)
    assert check(d, p) == []
    swapped = p | {"ddr3_addr[3]": p["ddr3_dm[0]"], "ddr3_dm[0]": p["ddr3_addr[3]"]}
    assert "DRAM_ADDR_IN_DATA_LANE" in rules(d, swapped)


def test_dq_bits_may_swap_inside_a_byte():
    d = spec.load(ROOT / "examples/a7_ddr3.yaml")
    p = plan(d)
    assert check(d, p | {"ddr3_dq[0]": p["ddr3_dq[5]"], "ddr3_dq[5]": p["ddr3_dq[0]"]}) == []


def test_ddr4_rules(tmp_path):
    d = design_from(tmp_path, [DDR4], part=KU)
    p = plan(d)
    assert check(d, p) == []
    at = d.package.by_ball
    addr = at[p["ddr4_adr[0]"]].bank
    assert addr in (45, 67)       # three banks: address goes in the middle
    assert at[p["ddr4_sys_clk_p"]].clock_capable == "GC"
    swapped = p | {"ddr4_dq[0]": p["ddr4_dm_dbi_n[0]"], "ddr4_dm_dbi_n[0]": p["ddr4_dq[0]"]}
    assert "DRAM_LANE_POSITION" in rules(d, swapped)
    vrp = next(q.ball for q in d.package.io_banks[addr] if q.is_vr)
    assert "DRAM_VRP_USED" in rules(d, p | {"ddr4_reset_n": vrp})


@pytest.mark.parametrize("options", [
    dict(width=72, banks=[44, 45, 46, 47, 48]),     # five allowed, three used
    dict(width=32, addr_bank=44),                   # the address bank is at the end of its column
    dict(width=32, addr_bank=48, edge="bottom"),
], ids=str)
def test_ddr4_bank_options_give_a_legal_plan(tmp_path, options):
    d = design_from(tmp_path, [dict(name="d", kind="dram", type="ddr4", sys_clk=True) | options], part=KU)
    assert check(d, plan(d)) == []


@pytest.mark.parametrize("options", [dict(width=32, banks=[44, 46]), dict(width=72, addr_bank=44)], ids=str)
def test_impossible_ddr4_banks_are_no_solution(tmp_path, options):
    d = design_from(tmp_path, [dict(name="d", kind="dram", type="ddr4", sys_clk=True) | options], part=KU)
    with pytest.raises(PlanError, match="no set of adjacent banks"):
        plan(d)


def test_address_may_skip_a_lane_that_holds_data(tmp_path):
    d = design_from(tmp_path, [DDR3 | dict(addr_bank=34, byte_lanes=["34.T1", "35.T0"])])
    p = plan(d)
    assert check(d, p) == [] and lanes_of(d, p, "ddr3_addr") <= {(34, 0), (34, 2), (34, 3)}


def test_locking_a_signal_onto_the_wrong_ball_of_a_lane(tmp_path):
    d = design_from(tmp_path, [DDR3], pins={"ddr3_dq[0]": "P5"})          # the lane's DQS ball
    with pytest.raises(PlanError, match="byte 0 does not fit"):
        plan(d)
    dm_ball = next(p.ball for p in spec.find_package(KU).lane(45, 1) if p.lane_pos == 0)
    d = design_from(tmp_path, [DDR4 | dict(width=16)], part=KU, pins={"ddr4_dq[0]": dm_ball})
    with pytest.raises(PlanError, match="byte 0 does not fit"):
        plan(d)


def test_reset_n_may_be_locked_outside_the_address_bank(tmp_path):
    d = design_from(tmp_path, [DDR3 | dict(addr_bank=34)], pins={"ddr3_reset_n": "H4"})
    assert d.package.by_ball["H4"].bank == 35 and check(d, plan(d)) == []


def test_keep_accepts_address_on_the_spare_balls_of_a_data_lane(tmp_path):
    d = design_from(tmp_path, [DDR4], part=KU)
    p = plan(d)
    addr_bank = d.package.by_ball[p["ddr4_adr[0]"]].bank
    data_lane = next(lane for bank, lane in sorted(lanes_of(d, p, "ddr4_dq[")) if bank == addr_bank)
    spare = next(q.ball for q in d.package.lane(addr_bank, data_lane) if q.lane_pos == 1)
    edited = p | {"ddr4_adr[0]": spare}
    assert check(d, edited) == [] and plan(d, keep=edited) == edited
    del edited["ddr4_adr[5]"]
    assert check(d, plan(d, keep=edited)) == []


def test_two_controllers_never_share_a_byte_lane(tmp_path):
    a = dict(name="a", kind="dram", type="ddr4", width=16, sys_clk=True, addr_bank=44, byte_lanes=["45.T0", "45.T1"])
    b = dict(name="b", kind="dram", type="ddr4", width=16, sys_clk=True, addr_bank=45)
    d = design_from(tmp_path, [a, b], part=KU)
    with pytest.raises(PlanError, match="b: no set of adjacent banks"):
        plan(d)
    d = design_from(tmp_path, [a, b | dict(addr_bank=46)], part=KU)
    p = plan(d)
    assert check(d, p) == []
    spare = next(q.ball for q in d.package.lane(45, 0) if q.lane_pos == 1)
    assert "DRAM_LANE_SHARED" in rules(d, p | {"b_adr[0]": spare})


def test_partial_locks_steer_a_byte(tmp_path):
    d = design_from(tmp_path, [DDR3], pins={"ddr3_dqs_p[0]": "P5", "ddr3_dqs_n[0]": "P4", "ddr3_dq[3]": "N4"})
    p = plan(d)
    assert check(d, p) == [] and p["ddr3_dq[3]"] == "N4" and d.package.by_ball[p["ddr3_dq[0]"]].lane == 3


def test_a_locked_address_ball_fixes_the_address_bank(tmp_path):
    d = design_from(tmp_path, [DDR3], pins={"ddr3_addr[7]": "AB2"})
    p = plan(d)
    assert check(d, p) == [] and d.package.by_ball[p["ddr3_ck_p[0]"]].bank == 34


CLOCK = dict(name="board", kind="gpio", std="LVCMOS33", signals={"clk": {"clock": True}})


def missing_clock(design, pinout):
    return [f for f in check(design, pinout) if f.rule == "DRAM_NO_SYSCLK"]


def test_warns_without_any_clock_for_the_controller(tmp_path):
    d = design_from(tmp_path, [DDR3 | dict(sys_clk=False)])
    [found] = missing_clock(d, plan(d))
    assert found.level == "warning" and "T5/U5 (bank 34)" in found.message


def test_a_clock_in_another_column_does_not_count(tmp_path):
    d = design_from(tmp_path, [DDR3 | dict(sys_clk=False), CLOCK], pins={"clk": "W19"})
    [found] = missing_clock(d, plan(d))
    assert "clk is in bank 14, in another column" in found.message and found.balls == ("W19",)


def test_a_plain_clock_in_the_column_is_enough(tmp_path):
    clock = CLOCK | dict(std="SSTL135")
    d = design_from(tmp_path, [DDR3 | dict(sys_clk=False), clock], pins={"clk": "T5"}, internal_vref=[34])
    assert missing_clock(d, plan(d)) == []


def test_a_receive_clock_cannot_run_the_controller(tmp_path):
    rx = dict(name="rx", kind="ioserdes", dir="rx", lanes=1, std="LVDS_25", bank=35)
    d = design_from(tmp_path, [DDR3 | dict(sys_clk=False, width=8, addr_bank=34), rx])
    p = plan(d)
    assert d.package.by_ball[p["rx_clk_p"]].bank == 35 and len(missing_clock(d, p)) == 1


def test_two_controllers_may_share_a_system_clock(tmp_path):
    a = dict(name="a", kind="dram", type="ddr4", width=16, addr_bank=44, sys_clk=True)
    d = design_from(tmp_path, [a, dict(name="b", kind="dram", type="ddr4", width=16, addr_bank=46)], part=KU)
    assert check(d, plan(d)) == []


def test_a_system_clock_in_the_wrong_column(tmp_path):
    d = design_from(tmp_path, [DDR3])
    assert "DRAM_SYSCLK_COLUMN" in rules(d, plan(d) | {"ddr3_sys_clk_p": "W19", "ddr3_sys_clk_n": "W20"})
