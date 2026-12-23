"""Reading package files and package delays."""
import pytest

from ballout import spec
from ballout.package import Package
from helpers import ROOT


@pytest.mark.parametrize("name, family", [
    ("xc7a100tfgg484", "7series"), ("xa7a100tfgg484", "7series"), ("xq7k325trf900", "7series"),
    ("xcku035ffva1156", "ultrascale"), ("xqku5pffrb676", "ultrascale+"), ("xazu3egsfva625", "ultrascale+"),
])
def test_family_covers_automotive_and_defence_grades(name, family):
    assert Package(name, [("A1", "GND", None, "NA")]).family == family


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


def test_missing_part_says_where_to_get_it():
    with pytest.raises(ValueError, match="amd.com.*xc7k325tffg900pkg.txt"): spec.find_package("xc7k325tffg900")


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
