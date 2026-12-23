import csv
import json
from pathlib import Path

import pytest
import yaml

from ballout import spec
from ballout.checks import check
from ballout.cli import main
from ballout.model import PlanError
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


def test_system_clock_is_drawn_apart_from_ck(tmp_path):
    from ballout.render import _colours
    colours = _colours(design_from(tmp_path, [DDR4], part=KU))
    assert colours["ddr4 sys_clk in"] != colours["ddr4 addr/cmd"]


def test_gt_rules(tmp_path):
    d = design_from(tmp_path, [dict(name="gt", kind="gt", lanes=8, quad=224)], part=KU)
    p = plan(d)
    assert check(d, p) == []
    gt = d.package.gt
    far = gt[227]["refclk"][0]
    assert "GT_REFCLK_REACH" in rules(d, p | {"gt_refclk_p": far["p"].ball, "gt_refclk_n": far["n"].ball})
    assert "GT_LANE_SPLIT" in rules(d, p | {f"gt_{l}[{i}]": p[f"gt_{l}[{1 - i}]"] for l in ("txp", "txn") for i in (0, 1)})
    assert "GT_PIN" in rules(d, p | {"gt_txp[0]": p["gt_txn[0]"], "gt_txn[0]": p["gt_txp[0]"]})
    assert "GT_REFCLK_PIN" in rules(d, p | {"gt_refclk_p": p["gt_refclk_n"], "gt_refclk_n": p["gt_refclk_p"]})


def test_gt_shared_refclk_and_lane_order(tmp_path):
    d = design_from(tmp_path, [dict(name="a", kind="gt", lanes=2, channels=["216.3", "216.2"], refclk="216.1"),
                               dict(name="b", kind="gt", lanes=2, share_refclk="a")])
    p = plan(d)
    assert check(d, p) == [] and p["a_txp[0]"] == "D7" and p["a_refclk_p"] == "F10" and "b_refclk_p" not in p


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
    from ballout import delays
    f = tmp_path / "d.csv"
    f.write_text("#Top: x   Floorplan: y   Part: xcku035-ffva1156-2-i\n\n"
                 "IO Bank,Pin Number,Min Trace Delay (ps),Max Trace Delay (ps)\n67,A20,100.0,102.0\n0,B1,,\n")
    assert delays.read(f, "xcku035ffva1156") == {"A20": (100.0, 102.0)}


def test_delays_of_another_part_are_refused():
    from ballout import delays
    with pytest.raises(ValueError, match="xc7a100tfgg484-2, not xc7a35"):
        delays.read(ROOT / "parts/xc7a100tfgg484_delays.csv", "xc7a35tfgg484")


def test_missing_part_says_where_to_get_it():
    with pytest.raises(ValueError, match="amd.com.*xc7k325tffg900pkg.txt"): spec.find_package("xc7k325tffg900")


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
])
def test_bad_specs_say_what_is_wrong(tmp_path, block, message):
    with pytest.raises(ValueError, match=message): design_from(tmp_path, [block])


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
    from ballout.outputs import to_board
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=1), DDR3])
    pairs = render._pairs(to_board(d, plan(d)))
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
