"""The command line and the files it writes."""
import csv
import json
import re

from ballout.cli import main
from ballout.model import Board
from ballout.planner import plan
from helpers import DDR3, DDR4, KU, ROOT, RX, design_from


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


def test_internal_vref_voltage_follows_the_standard(tmp_path):
    from ballout.outputs import write_xdc
    for block, part, volts in ((DDR3, "xc7a100tfgg484", "0.675"), (DDR4 | dict(width=16), KU, "0.84")):
        d = design_from(tmp_path, [block], part=part)
        d.internal_vref = set(d.package.io_banks)
        write_xdc(d, Board.from_pinout(d, plan(d)), tmp_path / "pins.xdc")
        assert set(re.findall(r"INTERNAL_VREF (\S+)", (tmp_path / "pins.xdc").read_text())) == {volts}


def test_pinout_files_edited_elsewhere(tmp_path):
    from ballout.outputs import read_pinout
    path = tmp_path / "pinout.csv"
    path.write_text("\ufeffport,ball\na,f13\nb\n", encoding="utf-8")       # Excel's byte order mark, a short row
    assert read_pinout(path) == {"a": "F13"}


def test_system_clock_is_drawn_apart_from_ck(tmp_path):
    from ballout.render import _colours
    colours = _colours(design_from(tmp_path, [DDR4], part=KU))
    assert colours["ddr4 sys_clk in"] != colours["ddr4 addr/cmd"]


def test_every_differential_pair_is_outlined(tmp_path, monkeypatch):
    from ballout import render
    d = design_from(tmp_path, [RX, dict(name="gt", kind="gt", lanes=1), DDR3])
    pairs = render._pairs(Board.from_pinout(d, plan(d)))
    # 4 lanes + clock, TX + RX + reference clock, 2 DQS + CK + system clock
    assert len(pairs) == 5 + 3 + 4 and all(d.package.partner(p) == n for p, n, _ in pairs)
    seen = []
    monkeypatch.setattr(render, "draw", lambda *a: seen.append(a[-1]))
    example = str(ROOT / "examples/a7_ddr3.yaml")
    assert main(["plan", example, "-o", str(tmp_path / "o")]) == main(["plan", example, "-o", str(tmp_path / "o"), "--no-pairs"]) == 0
    assert seen == [True, False]
