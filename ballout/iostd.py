"""The I/O standards the planner and checker understand: supply, bank type, VREF."""
from dataclasses import dataclass


@dataclass(frozen=True)
class IoStandard:
    vcco: float
    banks: tuple          # bank types that support it
    diff: bool = False
    vref: bool = False    # single-ended input compares against VREF
    free_input: bool = False  # as an input without internal termination, any VCCO is fine


HR, HP, HD = "HR", "HP", "HD"
STANDARDS = {
    "LVCMOS33": IoStandard(3.3, (HR, HD)), "LVTTL": IoStandard(3.3, (HR, HD)),
    "LVCMOS25": IoStandard(2.5, (HR, HD)),
    "LVCMOS18": IoStandard(1.8, (HR, HP, HD)), "LVCMOS15": IoStandard(1.5, (HR, HP, HD)),
    "LVCMOS12": IoStandard(1.2, (HR, HP, HD)),
    "LVDS_25": IoStandard(2.5, (HR, HD), diff=True, free_input=True),
    "LVDS": IoStandard(1.8, (HP,), diff=True, free_input=True),
    "TMDS_33": IoStandard(3.3, (HR,), diff=True),
}
for volt, tag, banks in ((1.8, "18_I", (HR, HP)), (1.5, "15", (HR, HP)), (1.35, "135", (HR, HP)), (1.2, "12", (HP,))):
    STANDARDS[f"SSTL{tag}"] = IoStandard(volt, banks, vref=True)
    STANDARDS[f"DIFF_SSTL{tag}"] = IoStandard(volt, banks, diff=True)
STANDARDS["POD12"] = IoStandard(1.2, (HP,), vref=True)
STANDARDS["DIFF_POD12"] = IoStandard(1.2, (HP,), diff=True)


def get(name):
    if name not in STANDARDS:
        raise ValueError(f"unknown I/O standard {name!r}; known: {', '.join(sorted(STANDARDS))}")
    return STANDARDS[name]


def required_vcco(name, direction, diff_term=False):
    """VCCO the bank must have for this port, or None if any will do."""
    std = get(name)
    return None if direction == "in" and std.free_input and not diff_term else std.vcco
