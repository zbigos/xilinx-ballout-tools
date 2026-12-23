"""The lanes command: byte lanes of a part, with and without a design on it."""
import json

import pytest

from ballout.blocks.dram.planning import _fits_byte
from ballout.cli import main
from ballout.lanes import lane_table
from ballout.model import Board
from helpers import KU, ROOT, design_from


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
    d = design_from(tmp_path, [dict(name="m", kind="dram", type=kind, width=8)], part=part)
    board = Board(d)
    for row in lane_table(board):
        t = int(row["lane"][-1])
        assert (row["byte"] == "yes") == (_fits_byte(d.blocks[0], board, (row["bank"], t), 0)
                                          and (kind == "ddr3l" or row["type"] == "HP")), row["lane"]


@pytest.mark.parametrize("part", ["xc7a100tfgg484", KU])
def test_lanes_map_is_drawn(tmp_path, part):
    picture = tmp_path / "lanes.png"
    assert main(["lanes", part, "--map", str(picture)]) == 0
    assert picture.read_bytes().startswith(b"\x89PNG")
