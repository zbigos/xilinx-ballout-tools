"""The rules for every design, tried on edited pinouts."""
import pytest

from ballout import spec
from ballout.checks import check
from ballout.planner import plan
from helpers import KU, ROOT, design_from, rules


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


def test_hp_banks_take_at_most_1v8(tmp_path):
    adc = dict(name="g", kind="gpio", std="LVDS", banks=[44], signals={"a": {"diff": True, "dir": "in"}})
    d = design_from(tmp_path, [adc], part=KU, vcco={44: 3.3})
    assert "VCCO" in rules(d, plan(d))
    d = design_from(tmp_path, [adc], part=KU, vcco={44: 1.8})
    assert check(d, plan(d)) == []
