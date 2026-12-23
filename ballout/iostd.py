"""The I/O standards the planner and checker understand: supply, bank type, VREF."""
from dataclasses import dataclass


HR, HP, HD = "HR", "HP", "HD"
MAX_VCCO = {HR: 3.3, HP: 1.8, HD: 3.3}


@dataclass(frozen=True)
class IoStandard:
    vcco: float
    banks: tuple[str, ...]    # bank types that support it
    diff: bool = False
    vref: float | None = None   # volts a single-ended input compares against
    free_input: bool = False  # as an input without internal termination, any VCCO is fine


STANDARDS = {
    "LVCMOS33": IoStandard(3.3, (HR, HD)),
    "LVTTL": IoStandard(3.3, (HR, HD)),
    "LVCMOS25": IoStandard(2.5, (HR, HD)),
    "LVCMOS18": IoStandard(1.8, (HR, HP, HD)),
    "LVCMOS15": IoStandard(1.5, (HR, HP, HD)),
    "LVCMOS12": IoStandard(1.2, (HR, HP, HD)),
    "LVDS_25": IoStandard(2.5, (HR, HD), diff=True, free_input=True),
    "LVDS": IoStandard(1.8, (HP,), diff=True, free_input=True),
    "TMDS_33": IoStandard(3.3, (HR,), diff=True),
    "SSTL18_I": IoStandard(1.8, (HR, HP), vref=0.9),
    "SSTL15": IoStandard(1.5, (HR, HP), vref=0.75),
    "SSTL135": IoStandard(1.35, (HR, HP), vref=0.675),
    "SSTL12": IoStandard(1.2, (HP,), vref=0.6),
    "POD12": IoStandard(1.2, (HP,), vref=0.84),       # 70 % of VCCO, not half
    "DIFF_SSTL18_I": IoStandard(1.8, (HR, HP), diff=True),
    "DIFF_SSTL15": IoStandard(1.5, (HR, HP), diff=True),
    "DIFF_SSTL135": IoStandard(1.35, (HR, HP), diff=True),
    "DIFF_SSTL12": IoStandard(1.2, (HP,), diff=True),
    "DIFF_POD12": IoStandard(1.2, (HP,), diff=True),
}


def get(name: str | None) -> IoStandard:
    if name not in STANDARDS:
        raise ValueError(f"unknown I/O standard {name!r}; known: {', '.join(sorted(STANDARDS))}")
    return STANDARDS[name]


def supported(name: str | None, bank_type: str, direction: str) -> bool:
    """Whether a bank of this type offers the standard in this direction."""
    if name == "LVDS_25" and bank_type == HD:
        return direction == "in"         # HD banks have no LVDS driver
    return bank_type in get(name).banks


def required_vcco(name: str | None, direction: str, diff_term: bool = False) -> float | None:
    """VCCO the bank must have for this port, or None if any will do."""
    std = get(name)
    if direction == "in" and std.free_input and not diff_term:
        return None
    return std.vcco
