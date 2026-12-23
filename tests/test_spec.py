"""Bad specs are refused with a message that says what is wrong."""
import pytest

from helpers import DDR3, RX, design_from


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
