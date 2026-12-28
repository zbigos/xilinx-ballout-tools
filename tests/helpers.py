"""Shared by the tests: example blocks, a spec loader and shortcuts to the findings."""
from pathlib import Path

import yaml

from ballout import spec
from ballout.checks import check

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted((ROOT / "examples").glob("*.yaml"))

# Specs of one block, to vary with `DDR3 | dict(...)`
DDR3 = dict(name="ddr3", kind="dram", type="ddr3l", width=16, sys_clk=True)
DDR4 = dict(name="ddr4", kind="dram", type="ddr4", width=72, sys_clk=True)
RX = dict(name="rx", kind="ioserdes", dir="rx", lanes=4, std="LVDS_25")
KU = "xcku035ffva1156"


def design_from(tmp_path, blocks, part="xc7a100tfgg484", **top):
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(dict(part=part, blocks=blocks, **top)))
    return spec.load(path)


def rules(design, pinout): return {f.rule for f in check(design, pinout)}


def errors(design, pinout): return [f for f in check(design, pinout) if f.level == "error"]


def lanes_of(design, pinout, prefix):
    pins = [design.package.by_ball[ball] for port, ball in pinout.items() if port.startswith(prefix)]
    return {(p.bank, p.lane) for p in pins}
