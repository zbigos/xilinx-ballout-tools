import csv
import json
import re
from pathlib import Path

import pytest
import yaml

from ballout import spec
from ballout.checks import check
from ballout.cli import main
from ballout.model import Board, PlanError
from ballout.package import Package
from ballout.planner import plan

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted((ROOT / "examples").glob("*.yaml"))


def design_from(tmp_path, blocks, part="xc7a100tfgg484", **top):
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(dict(part=part, blocks=blocks, **top)))
    return spec.load(path)


def rules(design, pinout): return {f.rule for f in check(design, pinout)}


def errors(design, pinout): return [f for f in check(design, pinout) if f.level == "error"]


DDR3 = dict(name="ddr3", kind="dram", type="ddr3l", width=16)
DDR4 = dict(name="ddr4", kind="dram", type="ddr4", width=72, sys_clk=True)
RX = dict(name="rx", kind="ioserdes", dir="rx", lanes=4, std="LVDS_25")
KU = "xcku035ffva1156"


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_examples_plan_clean(path):
    d = spec.load(path)
    pinout = plan(d)
    assert set(pinout) == set(d.signals())
    assert check(d, pinout) == []


def test_reproduces_the_original_board_plan():
    pinout = plan(spec.load(ROOT / "examples/a7_ddr3.yaml"))
    golden = {r["port"]: r["ball"] for r in csv.DictReader(open(ROOT / "tests/golden_a7_ddr3.csv"))}
    assert {p: b for p, b in pinout.items() if p.startswith("ddr3_")} == golden


@pytest.mark.parametrize("changes, rule", [
    ({"ddr3_dq[0]": "G1", "ddr3_dq[8]": "R1"}, "DRAM_BYTE_SPLIT"),
    ({"ddr3_dqs_p[0]": "R1", "ddr3_dq[0]": "P5"}, "DRAM_DQS_PIN"),
    ({"ddr3_ck_p[0]": "T1", "ddr3_ck_n[0]": "R2", "ddr3_addr[0]": "U1"}, "DIFF_PAIR"),
    ({"ddr3_dqs_p[1]": "D1", "ddr3_dqs_n[1]": "E1"}, "DIFF_POLARITY"),
    ({"ddr3_addr[5]": "K1"}, "DRAM_ADDR_SPLIT"),
    ({"ddr3_dm[0]": "N3"}, "VREF_USED"),
    ({"clk100": "V22"}, "CLOCK_PIN"),
    ({"clk100": "W20"}, "CLOCK_N_SIDE"),
    ({"uart_tx": "K1"}, "VCCO"),
    ({"uart_tx": "A2"}, "NOT_AN_IO"),
    ({"uart_tx": "ZZ9"}, "BALL_UNKNOWN"),
    ({"uart_tx": "F14"}, "BALL_TWICE"),
    ({"uart_tx": "R22"}, "BALL_TWICE"),
    ({"uart_tx": "T21"}, "CONFIG_PIN"),
    ({"uart_tx": "F15"}, "LOCK_MOVED"),
    ({"qspi_cs_n": "V17"}, "QSPI_PIN"),
    ({"uart_tx": None}, "PORT_MISSING"),
    ({"mystery": "F15"}, "PORT_UNKNOWN"),
])
def test_checker_catches_edits(changes, rule):
    d = spec.load(ROOT / "examples/a7_ddr3.yaml")
    pinout = plan(d) | changes
    assert rule in rules(d, {p: b for p, b in pinout.items() if b})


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


def lanes_of(design, pinout, prefix):
    pins = [design.package.by_ball[ball] for port, ball in pinout.items() if port.startswith(prefix)]
    return {(p.bank, p.lane) for p in pins}


@pytest.mark.parametrize("options", [
    dict(width=72, banks=[44, 45, 46, 47, 48]),     # five allowed, three used
    dict(width=32, addr_bank=44),                   # the address bank is at the end of its column
    dict(width=32, addr_bank=48, edge="bottom"),
], ids=str)
def test_ddr4_bank_options_give_a_legal_plan(tmp_path, options):
    d = design_from(tmp_path, [dict(name="d", kind="dram", type="ddr4") | options], part=KU)
    assert check(d, plan(d)) == []


@pytest.mark.parametrize("options", [dict(width=32, banks=[44, 46]), dict(width=72, addr_bank=44)], ids=str)
def test_impossible_ddr4_banks_are_no_solution(tmp_path, options):
    d = design_from(tmp_path, [dict(name="d", kind="dram", type="ddr4") | options], part=KU)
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
    a = dict(name="a", kind="dram", type="ddr4", width=16, addr_bank=44, byte_lanes=["45.T0", "45.T1"])
    b = dict(name="b", kind="dram", type="ddr4", width=16, addr_bank=45)
    d = design_from(tmp_path, [a, b], part=KU)
    with pytest.raises(PlanError, match="b: no set of adjacent banks"):
        plan(d)
    d = design_from(tmp_path, [a, b | dict(addr_bank=46)], part=KU)
    p = plan(d)
    assert check(d, p) == []
    spare = next(q.ball for q in d.package.lane(45, 0) if q.lane_pos == 1)
    assert "DRAM_LANE_SHARED" in rules(d, p | {"b_adr[0]": spare})


def test_system_clock_is_drawn_apart_from_ck(tmp_path):
    from ballout.render import _colours
    colours = _colours(design_from(tmp_path, [DDR4], part=KU))
    assert colours["ddr4 sys_clk in"] != colours["ddr4 addr/cmd"]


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


def test_vcco_is_respected_when_planning(tmp_path):
    d = design_from(tmp_path, [RX | dict(diff_term=True)], vcco={13: 3.3, 14: 3.3, 15: 3.3, 34: 1.35, 35: 1.35})
    assert d.package.by_ball[plan(d)["rx_clk_p"]].bank == 16
    d = design_from(tmp_path, [RX | dict(diff_term=True)], vcco={b: 3.3 for b in (13, 14, 15, 16, 34, 35)})
    with pytest.raises(PlanError, match="no bank"): plan(d)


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


def test_hp_banks_take_at_most_1v8(tmp_path):
    adc = dict(name="g", kind="gpio", std="LVDS", banks=[44], signals={"a": {"diff": True, "dir": "in"}})
    d = design_from(tmp_path, [adc], part=KU, vcco={44: 3.3})
    assert "VCCO" in rules(d, plan(d))
    d = design_from(tmp_path, [adc], part=KU, vcco={44: 1.8})
    assert check(d, plan(d)) == []


def test_planner_keeps_lvds_outputs_off_hd_banks(tmp_path):
    source = (ROOT / f"parts/{KU}pkg.txt").read_text()
    hd_part = tmp_path / "xcku5pffva1156pkg.txt"
    hd_part.write_text(re.sub(r"(?m)^(\S+ +IO_\S+_64 .*) HR ", r"\1 HD ", source).replace(KU, "xcku5pffva1156"))
    out = dict(name="g", kind="gpio", std="LVDS_25", banks=[64], signals={"a": {"diff": True, "dir": "out"}})
    d = design_from(tmp_path, [out], part=str(hd_part))
    assert d.package.bank_type(64) == "HD"
    with pytest.raises(PlanError, match="no free LVDS_25 pair"):
        plan(d)


@pytest.mark.parametrize("name, family", [
    ("xc7a100tfgg484", "7series"), ("xa7a100tfgg484", "7series"), ("xq7k325trf900", "7series"),
    ("xcku035ffva1156", "ultrascale"), ("xqku5pffrb676", "ultrascale+"), ("xazu3egsfva625", "ultrascale+"),
])
def test_family_covers_automotive_and_defence_grades(name, family):
    assert Package(name, [("A1", "GND", None, "NA")]).family == family


def test_internal_vref_voltage_follows_the_standard(tmp_path):
    from ballout.outputs import write_xdc
    for block, part, volts in ((DDR3, "xc7a100tfgg484", "0.675"), (DDR4 | dict(width=16), KU, "0.84")):
        d = design_from(tmp_path, [block], part=part)
        d.internal_vref = set(d.package.io_banks)
        write_xdc(d, Board.from_pinout(d, plan(d)), tmp_path / "pins.xdc")
        assert set(re.findall(r"INTERNAL_VREF (\S+)", (tmp_path / "pins.xdc").read_text())) == {volts}


def test_keep_moves_nothing(tmp_path):
    d = design_from(tmp_path, [DDR3])
    first = plan(d)
    d = design_from(tmp_path, [DDR3, RX])
    second = plan(d, keep=first)
    assert {k: second[k] for k in first} == first and check(d, second) == []


def test_partial_locks_steer_a_byte(tmp_path):
    d = design_from(tmp_path, [DDR3], pins={"ddr3_dqs_p[0]": "P5", "ddr3_dqs_n[0]": "P4", "ddr3_dq[3]": "N4"})
    p = plan(d)
    assert check(d, p) == [] and p["ddr3_dq[3]"] == "N4" and d.package.by_ball[p["ddr3_dq[0]"]].lane == 3


def test_half_locked_pairs_and_lanes_are_completed(tmp_path):
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=2)], pins={"rx_n[2]": "K22", "gt_rxn[1]": "A8"})
    p = plan(d)
    assert check(d, p) == [] and p["rx_p[2]"] == "K21" and p["gt_txp[1]"] == "B4"


def test_loads_files_without_a_device_line(tmp_path):
    """Layout of AMD's Zynq UltraScale+ downloads: comment lines first, no Device/Package line, six columns."""
    f = tmp_path / "xczu7evfbvb900pkg.txt"
    f.write_text("-- comment\n-- comment\n\n"
                 "Pin   Pin Name                  Memory Byte Group  Bank  I/O Type  Super Logic Region\n"
                 "A15   IO_L12N_AD8N_48           NA                 48    HD        NA\n"
                 "AE18  IO_L24P_T3U_N10_64        3U                 64    HP        NA\n"
                 "V1    MGTHRXN0_224              NA                 224   GTH       NA\n"
                 "T21   VCC_PSPLL                 NA                 NA    NA        NA\n\n"
                 "Total Number of Pins  900\n")
    pk = spec.find_package(str(f))
    assert (pk.name, pk.family, len(pk.pins)) == ("xczu7evfbvb900", "ultrascale+", 4)
    assert pk.bank_type(48) == "HD" and pk.by_ball["AE18"].lane_pos == 10 and list(pk.gt) == [224]


def test_delays_are_exported(tmp_path):
    out = tmp_path / "o"
    assert main(["plan", str(ROOT / "examples/a7_all.yaml"), "-o", str(out)]) == 0
    rows = {r["port"]: r for r in csv.DictReader(open(out / "delays.csv"))}
    assert set(rows) == {r["port"] for r in csv.DictReader(open(out / "pinout.csv"))}
    assert all(float(r["min_ps"]) <= float(r["mean_ps"]) <= float(r["max_ps"]) for r in rows.values())
    vivado = {c[1]: c[4:6] for c in csv.reader(open(ROOT / "parts/xc7a100tfgg484_delays.csv")) if len(c) > 5}
    clk = rows["ddr3_ck_p[0]"]
    assert [float(clk["min_ps"]), float(clk["max_ps"])] == [float(v) for v in vivado[clk["ball"]]]


def test_no_delay_file_means_no_delay_export(tmp_path, capsys):
    out = tmp_path / "o"
    assert main(["plan", str(ROOT / "examples/ku035_adc.yaml"), "-o", str(out)]) == 0
    assert not (out / "delays.csv").exists() and "no delays.csv" in capsys.readouterr().out


def test_delays_accept_ultrascale_part_names(tmp_path):
    from ballout.delays import read_delays
    f = tmp_path / "d.csv"
    f.write_text("#Top: x   Floorplan: y   Part: xcku035-ffva1156-2-i\n\n"
                 "IO Bank,Pin Number,Min Trace Delay (ps),Max Trace Delay (ps)\n67,A20,100.0,102.0\n0,B1,,\n")
    assert read_delays(f, "xcku035ffva1156") == {"A20": (100.0, 102.0)}


def test_delays_of_another_part_are_refused():
    from ballout.delays import read_delays
    with pytest.raises(ValueError, match="xc7a100tfgg484-2, not xc7a35"):
        read_delays(ROOT / "parts/xc7a100tfgg484_delays.csv", "xc7a35tfgg484")


def test_missing_part_says_where_to_get_it():
    with pytest.raises(ValueError, match="amd.com.*xc7k325tffg900pkg.txt"): spec.find_package("xc7k325tffg900")


@pytest.mark.parametrize("pins", [
    {"gt_txp[0]": "D8", "gt_txn[0]": "A3"},
    {"rx_p[0]": "D8", "rx_n[0]": "A3", "rx_p[1]": "F13"},
], ids=["gt", "ioserdes"])
def test_locks_on_power_balls_are_refused(tmp_path, pins):
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=1)], pins=pins)
    assert d.package.by_ball["D8"].func == "GND"
    with pytest.raises(PlanError, match=r"\(GND\), which cannot carry it"):
        plan(d)


def test_a_locked_address_ball_fixes_the_address_bank(tmp_path):
    d = design_from(tmp_path, [DDR3], pins={"ddr3_addr[7]": "AB2"})
    p = plan(d)
    assert check(d, p) == [] and d.package.by_ball[p["ddr3_ck_p[0]"]].bank == 34


@pytest.mark.parametrize("block, message", [
    (DDR3 | dict(widht=16), "unknown option"),
    (dict(name="d", kind="dram", type="ddr4", width=16), "not 7series"),
    (RX | dict(factor=5), "factor 5"),
    (dict(name="g", kind="gpio", signals={"a": 1}), "set std"),
    (dict(name="x", kind="usb"), "block kind"),
    (dict(name="g", kind="gpio", std="LVDS_25", signals={"a": 1}), "differential standard; set diff: true"),
    (dict(name="g", kind="gpio", std="LVCMOS33", signals={"a": {"diff": True}}), "single-ended standard; set diff: false"),
    (RX | dict(diff=False), "differential standard"),
    (dict(name="g", kind="gpio", std="LVCMOS33", signals={"a": {"dir": "input"}}), "dir must be in, out or inout"),
    ("gpio", "expected a mapping"),
    (RX | dict(lanes=0), "lanes must be a whole number"),
    (RX | dict(lanes="4"), "lanes must be a whole number"),
    (dict(name="g", kind="gt", lanes=-1), "lanes must be a whole number"),
    (DDR3 | dict(width="x16"), "width must be a whole number"),
    (DDR3 | dict(banks=35), "banks must be a list"),
    (DDR3 | dict(addr_near=[5]), "addr_near must be"),
    (DDR3 | dict(byte_lanes=["35.T0", "13.T3"]), "no byte lane 13.T3"),       # bank 13 is only partly bonded out
    (RX | dict(near="ZZ9"), "near: .* no ball ZZ9"),
    (dict(name="g", kind="gpio", std="LVCMOS33", signals=["led"]), "signals must map"),
    (dict(name="g", kind="gpio", std="LVCMOS33", signals={"led": "out"}), "count must be"),
])
def test_bad_specs_say_what_is_wrong(tmp_path, block, message):
    with pytest.raises(ValueError, match=message): design_from(tmp_path, [block])


@pytest.mark.parametrize("top, message", [
    (dict(avoid="A1"), "avoid: expected a list"),
    (dict(avoid=["ZZ9"]), "avoid: .* no ball ZZ9"),
    (dict(internal_vref=34), "internal_vref: expected a list"),
    (dict(internal_vref=[99]), "no I/O bank"),
    (dict(vcco=[3.3]), "vcco: expected a mapping"),
    (dict(pins={"typo": "F13"}), "typo is not a port"),
    (dict(pins={"rx_p[0]": "ZZ9"}), "no ball ZZ9"),
])
def test_bad_top_level_keys_say_what_is_wrong(tmp_path, top, message):
    with pytest.raises(ValueError, match=message):
        design_from(tmp_path, [RX], **top)


def test_ball_names_may_be_lower_case(tmp_path):
    d = design_from(tmp_path, [RX | dict(near="k21")], avoid=["f13"], pins={"rx_p[0]": "k21"})
    assert d.avoid == {"F13"} and d.locks == {"rx_p[0]": "K21"} and d.blocks[0].opt["near"] == "K21"


def test_pinout_files_edited_elsewhere(tmp_path):
    from ballout.outputs import read_pinout
    path = tmp_path / "pinout.csv"
    path.write_text("\ufeffport,ball\na,f13\nb\n", encoding="utf-8")       # Excel's byte order mark, a short row
    assert read_pinout(path) == {"a": "F13"}


def test_cli_reports_bad_input_with_exit_code_2(tmp_path, capsys):
    broken = tmp_path / "broken.yaml"
    broken.write_text("part: [x\n")
    assert main(["plan", str(broken), "--json"]) == 2
    assert "not valid YAML" in json.loads(capsys.readouterr().out)["error"]
    golden = str(ROOT / "tests/golden_a7_ddr3.csv")
    assert main(["banks", "xc7a100tfgg484", "--pinout", golden]) == 2      # a bare part has no ports to match
    assert main(["pins", "xc7a100tfgg484", "--ball", "ZZ9"]) == 2
    capsys.readouterr()
    assert main(["pins", "xc7a100tfgg484", "--ball", "f13", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["ball"] == "F13"


def test_cli_round_trip(tmp_path, capsys):
    example, out = str(ROOT / "examples/a7_all.yaml"), tmp_path / "o"
    assert main(["plan", example, "-o", str(out), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert {f.name for f in out.iterdir()} == {"pinout.csv", "all_balls.csv", "delays.csv", "pins.xdc", "report.md", "report.json",
                                               "ballmap.png", "ballmap.pdf"}
    text = (out / "pinout.csv").read_text()
    assert main(["check", example, str(out / "pinout.csv")]) == 0
    ball = next(r["ball"] for r in csv.DictReader(text.splitlines()) if r["port"] == "clk100")
    (out / "bad.csv").write_text(text.replace(f"clk100,{ball},", "clk100,Y19,"))
    capsys.readouterr()
    assert main(["check", example, str(out / "bad.csv"), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["findings"][0]["rule"] == "CLOCK_N_SIDE"
    assert main(["check", example, "missing.csv"]) == 2
    capsys.readouterr()
    assert main(["pins", "xc7a100tfgg484", "--bank", "35", "--clock", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 8
    assert main(["banks", KU]) == 0


def test_every_differential_pair_is_outlined(tmp_path, monkeypatch):
    from ballout import render
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=1), DDR3])
    pairs = render._pairs(Board.from_pinout(d, plan(d)))
    # 4 lanes + clock, TX + RX + reference clock, 2 DQS + CK
    assert len(pairs) == 5 + 3 + 3 and all(d.package.partner(p) == n for p, n, _ in pairs)
    seen = []
    monkeypatch.setattr(render, "draw", lambda *a: seen.append(a[-1]))
    example = str(ROOT / "examples/a7_ddr3.yaml")
    assert main(["plan", example, "-o", str(tmp_path / "o")]) == main(["plan", example, "-o", str(tmp_path / "o"), "--no-pairs"]) == 0
    assert seen == [True, False]


def test_readme_lists_every_key():
    from ballout.blocks import KINDS, gpio
    from ballout.spec import KEYS
    text = (ROOT / "README.md").read_text().split("## All spec keys")[1].split("### `qspi`")[0]
    listed = {}
    for part in text.split("### ")[1:]:
        heading, *lines = part.splitlines()
        listed[heading.strip("`")] = {l.split("`")[1] for l in lines if l.startswith("| `")}
    expected = {kind: set(cls.options) for kind, cls in KINDS.items() if cls.options}
    expected |= {"Whole design": KEYS, "Every block": {"name", "kind", "edge", "near"}, "Each `gpio` signal": gpio.SIGNAL_OPTIONS}
    assert listed == expected


def test_readme_spec_does_what_it_says(tmp_path):
    readme = (ROOT / "README.md").read_text()
    path = tmp_path / "readme.yaml"
    path.write_text(readme.split("## Describing a design")[1].split("```yaml\n")[1].split("```")[0])
    d = spec.load(path)
    p = plan(d)
    assert check(d, p) == []
    assert p["clk100"] == "W19" and p["cam_n[0]"] == "A20" and p["pcie_txp[0]"] == "D7" and p["pcie_refclk_p"] == "F10"
    assert not {"N13", "N14"} & set(p.values())
    main(["plan", str(path), "-o", str(tmp_path / "o")])
    assert (tmp_path / "o/report.md").read_text() == (ROOT / "docs/readme_report.md").read_text()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_readme_shows_the_real_example(path):
    readme = (ROOT / "README.md").read_text()
    assert f"```yaml\n{path.read_text().rstrip()}\n```" in readme
    assert f"docs/img/{path.stem}.png" in readme and (ROOT / f"docs/img/{path.stem}.png").is_file()


def test_lanes_command(tmp_path, capsys):
    example, out = str(ROOT / "examples/a7_ddr3.yaml"), tmp_path / "o"
    assert main(["lanes", "xc7a100tfgg484", "--bank", "35", "--json"]) == 0
    lanes = {row["lane"]: row for row in json.loads(capsys.readouterr().out)}
    assert list(lanes) == ["35.T0", "35.T1", "35.T2", "35.T3"]
    assert lanes["35.T3"]["dqs"] == ["P5", "P4"] and lanes["35.T3"]["spare"] == ["N3"] and lanes["35.T3"]["byte"] == "yes"

    main(["plan", example, "-o", str(out)])
    capsys.readouterr()
    assert main(["lanes", example, "--pinout", str(out / "pinout.csv"), "--bank", "35", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[3]
    assert row["used_by"] == ["ddr3"] and row["byte"].startswith("no")
    assert main(["lanes", KU]) == 0 and "DDR4 needs an HP bank" in capsys.readouterr().out
    assert main(["lanes", KU, "--bank", "99"]) == 2


@pytest.mark.parametrize("part, kind", [("xc7a100tfgg484", "ddr3l"), (KU, "ddr4")])
def test_lanes_agree_with_the_planner(tmp_path, part, kind):
    from ballout.lanes import lane_table
    from ballout.model import Board
    d = design_from(tmp_path, [dict(name="m", kind="dram", type=kind, width=8)], part=part)
    board = Board(d)
    for row in lane_table(board):
        t = int(row["lane"][-1])
        assert (row["byte"] == "yes") == (d.blocks[0]._fits_byte(board, (row["bank"], t), 0)
                                          and (kind == "ddr3l" or row["type"] == "HP")), row["lane"]


@pytest.mark.parametrize("part", ["xc7a100tfgg484", KU])
def test_lanes_map_is_drawn(tmp_path, part):
    picture = tmp_path / "lanes.png"
    assert main(["lanes", part, "--map", str(picture)]) == 0
    assert picture.read_bytes().startswith(b"\x89PNG")
