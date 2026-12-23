"""IOSERDES blocks: planning and rules."""
from ballout.checks import check
from ballout.planner import plan
from helpers import RX, design_from, errors, rules


def test_ioserdes_rules(tmp_path):
    d = design_from(tmp_path, [RX])
    p = plan(d)
    assert check(d, p) == []
    pk = d.package
    home = pk.by_ball[p["rx_clk_p"]].bank
    other = next((a, pk.partner(a)) for b, pins in pk.io_banks.items() if b != home
                 for a in pins if a.pol == "P" and not a.is_config)
    moved = p | {"rx_p[0]": other[0].ball, "rx_n[0]": other[1].ball}
    assert "IOSERDES_CLOCK_BANK" in rules(d, moved)
    d = design_from(tmp_path, [RX | dict(clocking="mmcm")])
    assert not errors(d, moved)


def test_wide_single_ended_serdes_keeps_the_partner_free(tmp_path):
    d = design_from(tmp_path, [dict(name="tx", kind="ioserdes", dir="tx", lanes=3, factor=10, diff=False, std="LVCMOS25")])
    p = plan(d)
    assert check(d, p) == []
    mate = d.package.partner(d.package.by_ball[p["tx[0]"]]).ball
    assert "IOSERDES_WIDTH" in rules(d, p | {"tx[1]": mate})


def test_later_blocks_leave_the_partner_of_a_wide_lane_free(tmp_path):
    wide = dict(name="tx", kind="ioserdes", dir="tx", lanes=3, factor=10, diff=False, std="LVCMOS25", bank=16)
    narrow = dict(name="narrow", kind="ioserdes", dir="tx", lanes=8, diff=False, std="LVCMOS25", bank=16)
    io = dict(name="io", kind="gpio", std="LVCMOS25", banks=[16], signals={"a": 25})
    d = design_from(tmp_path, [wide, io])
    p = plan(d)
    assert check(d, p) == []
    d = design_from(tmp_path, [narrow, wide])            # the lanes that `keep` holds count too
    lanes = {port: ball for port, ball in p.items() if port.startswith("tx")}
    assert check(d, plan(d, keep=lanes)) == []


def test_missing_lanes_may_join_any_bank_the_link_already_uses(tmp_path):
    d = design_from(tmp_path, [RX | dict(clocking="mmcm")])
    pk = d.package
    pairs = {b: [(p, pk.partner(p)) for p in pk.io_banks[b] if p.pol == "P" and p.lane is not None] for b in (15, 16)}
    clock = next(p for p, _ in pairs[16] if p.clock_capable)
    keep = {"rx_clk_p": clock.ball, "rx_clk_n": pk.partner(clock).ball}
    for i in range(3):
        keep |= {f"rx_p[{i}]": pairs[15][i][0].ball, f"rx_n[{i}]": pairs[15][i][1].ball}
    d.avoid = {p.ball for p in pk.io_banks[15]} - set(keep.values())          # bank 15 is full
    lane = plan(d, keep=keep)["rx_p[3]"]
    assert pk.by_ball[lane].bank == 16
