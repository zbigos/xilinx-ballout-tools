"""The DRAM interface: its options and signals, and what both planning and checking need to know about it."""
from typing import Any

from ...model import Board, Finding, Signal, diff
from ...package import Package, Pin
from ..base import REQUIRED, Block
from . import checking, planning
from .lanes import LANE_ROLES, LEFT_OVER, Lane, is_reset, lane_name, parse_lane

TYPES = {           # data standard, address standard, families
    "ddr3": ("SSTL15", "SSTL15", ("7series",)),
    "ddr3l": ("SSTL135", "SSTL135", ("7series",)),
    "ddr4": ("POD12", "SSTL12", ("ultrascale", "ultrascale+")),
}


class Dram(Block):
    kind = "dram"
    options = {
        "type": REQUIRED, "width": REQUIRED,     # data bits, multiple of 8
        "addr_bits": None,                       # ddr3: A0..; default 16. ddr4: 17 (A14-A16 = WE/CAS/RAS)
        "bg_bits": 1,                            # ddr4: 1 for x16 chips, 2 for x4/x8
        "dm": True, "sys_clk": False,            # sys_clk: also place the controller's differential clock
        "banks": None, "addr_bank": None,        # restrict or fix the choice
        "addr_lanes": None, "byte_lanes": None,  # e.g. [0, 1, 2] and ["35.T3", "35.T0"] (byte 0 first)
        "addr_near": None,                       # [col, row] the address balls gather around
        "dci_cascade": False, "prefix": None,
    }

    def __init__(self, opts: dict[str, Any], package: Package) -> None:
        super().__init__(opts, package)
        o = self.opt
        if o["type"] not in TYPES:
            raise ValueError(f"{self.name}: type must be one of {sorted(TYPES)}")
        self.data_std, self.addr_std, families = TYPES[o["type"]]
        if package.family not in families:
            raise ValueError(f"{self.name}: {o['type']} is supported on {'/'.join(families)}, not {package.family}")
        if o["width"] % 8 or o["width"] > 80:
            raise ValueError(f"{self.name}: width must be a multiple of 8, up to 80")
        self.nbytes = o["width"] // 8
        self.ddr4 = o["type"] == "ddr4"
        self.addr_bits = o["addr_bits"] or (17 if self.ddr4 else 16)
        self.diff_suffix = ("_t", "_c") if self.ddr4 else ("_p", "_n")
        self.prefix = f"{self.name}_" if o["prefix"] is None else o["prefix"]
        self.byte_lanes = [parse_lane(text) for text in o["byte_lanes"] or []]
        if self.byte_lanes and len(self.byte_lanes) != self.nbytes:
            raise ValueError(f"{self.name}: byte_lanes needs {self.nbytes} entries")
        if absent := [lane_name(lane) for lane in self.byte_lanes if not package.lane(*lane)]:
            raise ValueError(f"{self.name}: {package.name} has no byte lane {', '.join(absent)}")
        if o["addr_near"] and len(o["addr_near"]) != 2:
            raise ValueError(f"{self.name}: addr_near must be [column, row]")

    def byte_signals(self, k: int) -> list[Signal]:
        common: dict[str, Any] = dict(block=self.name, group=f"{self.name} byte {k}")
        out = diff(f"{self.prefix}dqs[{k}]", self.diff_suffix, role="dqs", dir="inout",
                   std="DIFF_" + self.data_std, **common)
        out += [Signal(f"{self.prefix}dq[{8 * k + i}]", role="dq", dir="inout", std=self.data_std, **common)
                for i in range(8)]
        if self.opt["dm"]:
            name, direction = ("dm_dbi_n", "inout") if self.ddr4 else ("dm", "out")
            out.append(Signal(f"{self.prefix}{name}[{k}]", role="dm", dir=direction, std=self.data_std, **common))
        return out

    def addr_signals(self) -> list[Signal]:
        names = [f"{'adr' if self.ddr4 else 'addr'}[{i}]" for i in range(self.addr_bits)]
        if self.ddr4:
            names += ["ba[0]", "ba[1]"] + [f"bg[{i}]" for i in range(self.opt["bg_bits"])] + ["act_n"]
        else:
            names += ["ba[0]", "ba[1]", "ba[2]", "ras_n", "cas_n", "we_n"]
        names += ["cs_n[0]", "odt[0]", "cke[0]", "reset_n"]
        common: dict[str, Any] = dict(block=self.name, dir="out", group=f"{self.name} addr/cmd")
        ck = diff(f"{self.prefix}ck[0]", self.diff_suffix, role="ck", std="DIFF_" + self.addr_std, **common)
        return ck + [Signal(self.prefix + name, role="addr", std=self.addr_std, **common) for name in names]

    def clock_signals(self) -> list[Signal]:
        if not self.opt["sys_clk"]:
            return []
        return diff(f"{self.name}_sys_clk", block=self.name, role="sysclk", dir="in", std="DIFF_" + self.addr_std,
                    clock=True, group=f"{self.name} sys_clk in")

    def signals(self) -> list[Signal]:
        data = [s for k in range(self.nbytes) for s in self.byte_signals(k)]
        return data + self.addr_signals() + self.clock_signals()

    def other_drams(self, board: Board, lane: Lane) -> set[str]:
        """Names of other DRAM blocks with a signal in this lane."""
        there = [board.signal_at[p.ball] for p in self.package.lane(*lane) if p.ball in board.signal_at]
        return {s.block for s in there if s.block != self.name and s.role in LANE_ROLES and not is_reset(s)}

    def may_join_data(self, pin: Pin) -> bool:
        """DDR4: address signals may use the two balls of a data lane that the byte leaves over."""
        return self.ddr4 and pin.lane_pos in LEFT_OVER

    def place(self, board: Board) -> None:
        planning.place(self, board)

    def check(self, board: Board) -> list[Finding]:
        return checking.check(self, board)
