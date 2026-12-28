"""The examples and the README stay true."""
import csv

import pytest

from ballout import spec
from ballout.checks import check
from ballout.cli import main
from ballout.planner import plan
from helpers import EXAMPLES, ROOT


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_examples_plan_clean(path):
    d = spec.load(path)
    pinout = plan(d)
    assert set(pinout) == set(d.signals())
    assert check(d, pinout) == []


def test_reproduces_the_original_board_plan():
    pinout = plan(spec.load(ROOT / "examples/a7_ddr3.yaml"))
    golden = {r["port"]: r["ball"] for r in csv.DictReader(open(ROOT / "tests/golden_a7_ddr3.csv"))}
    # that board came without a system clock for the controller, which the example has since added
    assert {p: b for p, b in pinout.items() if p.startswith("ddr3_") and "sys_clk" not in p} == golden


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
