"""DDR3/DDR3L on 7 series (MIG, UG586) and DDR4 on UltraScale/UltraScale+ (PG150)."""
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from itertools import combinations
from statistics import fmean as mean
from typing import Any

from ..model import Board, Finding, PlanError, Signal, diff, free_pairs
from ..package import Package, Pin
from .base import REQUIRED, Block

Lane = tuple[int, int | None]           # (bank, 0..3 for T0..T3), or None for a ball outside the lanes
LaneSet = tuple[int, ...]               # lanes of one bank, e.g. (0, 1, 2)
Report = Callable[..., None]            # err(rule, message, *ports)

TYPES = {           # data standard, address standard, families
    "ddr3": ("SSTL15", "SSTL15", ("7series",)),
    "ddr3l": ("SSTL135", "SSTL135", ("7series",)),
    "ddr4": ("POD12", "SSTL12", ("ultrascale", "ultrascale+")),
}
# DDR4: which of N0..N12 in a byte lane carries what (PG150). Address may borrow the two left over.
POSITIONS = {"dm": (0,), "dqs": (6, 7), "dq": (2, 3, 4, 5, 8, 9, 10, 11)}
LEFT_OVER = (1, 12)
LANE_ROLES = ("dq", "dqs", "dm", "ck", "addr")      # tied to the memory controller's byte lanes
BYTE_BALLS = 11                                     # DQ, DQS and DM: how much a byte weighs against the address bus


def parse_lane(text: object) -> Lane:
    m = re.fullmatch(r"(\d+)[./ ]?T([0-3])", str(text))
    if not m:
        raise ValueError(f"byte lane {text!r}: write it as BANK.T#, e.g. 35.T0")
    return int(m[1]), int(m[2])


def lane_name(lane: Lane) -> str:
    return f"{lane[0]}.T{lane[1]}"


def mean_along(pins: list[Pin], edge: str) -> float:
    return mean(p.along(edge) for p in pins)


def is_reset(signal: Signal) -> bool:
    """reset_n is slow and static, so it may leave the address bank."""
    return signal.port.endswith("reset_n")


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

    # ---------------------------------------------------------------- signals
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

    # --------------------------------------------------------------- planning
    def place(self, board: Board) -> None:
        if not board.missing(self.signals()):
            return
        byte_lanes, addr_bank, addr_lanes = self._choose_lanes(board)
        edge = self._edge(byte_lanes)
        addr = self._addr_pins(board, addr_bank, addr_lanes)
        data = [p for lane in byte_lanes for p in self.package.lane(*lane)]
        # +1 or -1: which way the fly-by runs along the edge, from the address block to the last byte
        toward = 1 if mean_along(addr, edge) <= mean_along(data, edge) else -1
        for k, lane in enumerate(byte_lanes):
            self._place_byte(board, k, lane, edge, toward)
        self._place_clock(board, addr_bank, addr_lanes)
        self._place_addr(board, addr_bank, addr_lanes, edge, toward)

    def _free(self, board: Board, lane: Lane) -> list[Pin]:
        """Balls of a lane that this interface may still take. A lane serves one memory controller only."""
        if self._other_drams(board, lane):
            return []
        return [p for p in self.package.lane(*lane) if board.usable(p)]

    def _other_drams(self, board: Board, lane: Lane) -> set[str]:
        """Names of other DRAM blocks with a signal in this lane."""
        there = [board.signal_at[p.ball] for p in self.package.lane(*lane) if p.ball in board.signal_at]
        return {s.block for s in there if s.block != self.name and s.role in LANE_ROLES and not is_reset(s)}

    def _addr_pins(self, board: Board, bank: int, lanes: LaneSet) -> list[Pin]:
        """Balls for the address block: those it already holds and the free ones of its lanes."""
        held = [pin for s in self.addr_signals() if (pin := board.pin(s.port))]
        return held + [p for t in lanes for p in self._free(board, (bank, t))]

    def _choose_lanes(self, board: Board) -> tuple[list[Lane], int, LaneSet]:
        """(byte lanes in byte order, address bank, address lanes) with the lowest total ball cost."""
        fixed = self._fixed_lanes(board)
        loose = [k for k in range(self.nbytes) if k not in fixed]
        lanes: list[Lane] = [(bank, t) for bank in self.package.io_banks for t in range(4)]
        usable = [lane for lane in lanes
                  if loose and lane not in fixed.values() and self._fits_byte(board, lane, loose[0])]
        usable.sort(key=self._lane_cost)
        started = self._started_addr_lanes(board, fixed)
        n_addr = len(self.addr_signals())
        best = None
        for banks in self._bank_sets(board):
            if not {bank for bank, _ in fixed.values()} <= set(banks):
                continue
            for addr_bank, addr_lanes in self._addr_choices(board, banks, started):
                taken = {(addr_bank, t) for t in addr_lanes} | started
                if taken & set(fixed.values()):
                    continue
                picked = [lane for lane in usable if lane[0] in banks and lane not in taken][:len(loose)]
                if len(picked) < len(loose):
                    continue
                addr = self._addr_pins(board, addr_bank, addr_lanes)
                cost = (BYTE_BALLS * sum(self._lane_cost(lane) for lane in [*picked, *fixed.values()])
                        + n_addr * mean(self.cost(p) for p in addr))
                has_gap = len(addr_lanes) > 0 and addr_lanes[-1] - addr_lanes[0] >= len(addr_lanes)
                if best is None or (has_gap, cost) < best[0]:
                    best = ((has_gap, cost), picked, addr_bank, addr_lanes)
        if best is None:
            hint = " (try other banks, or fewer fixed lanes)" if self.opt["banks"] or fixed else ""
            raise PlanError(f"{self.name}: no set of adjacent banks has room for {self.nbytes} byte lane(s) plus "
                            f"{n_addr} address/control balls in one bank{hint}")
        _, picked, addr_bank, addr_lanes = best
        edge = self._edge([*picked, *fixed.values()])
        self._sort_from_address(picked, edge, self._addr_pins(board, addr_bank, addr_lanes))
        chosen = fixed | dict(zip(loose, picked))
        return [chosen[k] for k in range(self.nbytes)], addr_bank, addr_lanes

    def _fixed_lanes(self, board: Board) -> dict[int, Lane]:
        """{byte: lane} dictated by the byte_lanes option or by balls the byte already holds."""
        out = dict(enumerate(self.byte_lanes))
        for k in range(self.nbytes):
            for s in self.byte_signals(k):
                if pin := board.pin(s.port):
                    out[k] = (pin.io_bank, pin.lane)
        return out

    def _started_addr_lanes(self, board: Board, data_lanes: dict[int, Lane]) -> set[Lane]:
        """Lanes that already hold address balls. A ball on N1 or N12 of a data lane does not claim that lane."""
        out = set()
        for s in self.addr_signals():
            pin = board.pin(s.port)
            if pin and not (self._may_join_data(pin) and (pin.io_bank, pin.lane) in data_lanes.values()):
                out.add((pin.io_bank, pin.lane))
        return out

    def _bank_sets(self, board: Board) -> list[list[int]]:
        """Candidate groups of one to three adjacent banks in one I/O column."""
        ok = [b for b in self.package.io_banks
              if board.accepts(b, self.addr_signals()[2]) and (not self.ddr4 or self.package.bank_type(b) == "HP")]
        if wanted := self.opt["banks"]:
            if bad := [b for b in wanted if b not in ok]:
                raise PlanError(f"{self.name}: bank(s) {bad} cannot run {self.addr_std} "
                                "(missing on this package, wrong bank type, or another VCCO)")
            ok = [b for b in ok if b in wanted]
        runs = [ok[i:i + n] for n in (1, 2, 3) for i in range(len(ok) - n + 1)]
        return [r for r in runs if r[-1] - r[0] == len(r) - 1 and len({self.package.column(b) for b in r}) == 1]

    def _addr_choices(self, board: Board, banks: list[int], started: set[Lane]) -> list[tuple[int, LaneSet]]:
        """[(bank, lanes)] with room for the address signals that still need a ball."""
        todo = board.missing(self.addr_signals())
        held = {pin.io_bank for s in self.addr_signals() if not is_reset(s) and (pin := board.pin(s.port))}
        out = []
        for bank in banks:
            if len(banks) == 3 and bank != banks[1]:
                continue
            if self.opt["addr_bank"] not in (None, bank) or not held <= {bank}:
                continue
            for lanes in self._addr_lane_sets(bank, started) if todo else [()]:
                if sum(len(self._free(board, (bank, t))) for t in lanes) >= len(todo):
                    out.append((bank, lanes))
        return out

    def _addr_lane_sets(self, bank: int, started: set[Lane]) -> list[LaneSet]:
        if wanted := self.opt["addr_lanes"]:
            return [tuple(sorted(wanted))]
        sets = [lanes for n in (1, 2, 3, 4) for lanes in combinations(range(4), n)]
        return [lanes for lanes in sets if {t for b, t in started if b == bank} <= set(lanes)]

    def _fits_byte(self, board: Board, lane: Lane, k: int) -> bool:
        todo = Counter(s.role for s in board.missing(self.byte_signals(k)))
        free = self._free(board, lane)
        if self.ddr4:
            return all(todo[role] <= sum(p.lane_pos in POSITIONS[role] for p in free) for role in POSITIONS)
        strobes = sum(p.is_dqs for p in free)
        return todo["dqs"] <= strobes and todo["dq"] + todo["dm"] <= len(free) - strobes

    def _lane_cost(self, lane: Lane) -> float:
        return mean(self.cost(p) for p in self.package.lane(*lane))

    def _sort_from_address(self, lanes: list[Lane], edge: str, addr: list[Pin]) -> None:
        """Bytes run along the edge, starting at the address end (the fly-by order)."""
        if not lanes:
            return

        def where(lane: Lane) -> float:
            return mean_along(self.package.lane(*lane), edge)

        lanes.sort(key=where)
        start = mean_along(addr, edge)
        if abs(where(lanes[-1]) - start) < abs(where(lanes[0]) - start):
            lanes.reverse()

    def _edge(self, lanes: list[Lane]) -> str:
        return self.opt["edge"] or self.package.side([p for lane in lanes for p in self.package.lane(*lane)])

    def _place_byte(self, board: Board, k: int, lane: Lane, edge: str, toward: int) -> None:
        if not self._fits_byte(board, lane, k):
            raise PlanError(f"{self.name}: byte {k} does not fit in lane {lane_name(lane)}")
        todo = defaultdict(list)
        for s in board.missing(self.byte_signals(k)):
            todo[s.role].append(s)
        free = self._free(board, lane)
        if self.ddr4:
            strobes = [p for p in free if p.lane_pos in POSITIONS["dqs"]]
            masks = [p for p in free if p.lane_pos in POSITIONS["dm"]]
            data = [p for p in free if p.lane_pos in POSITIONS["dq"]]
        else:
            strobes = [p for p in free if p.is_dqs]
            data = sorted([p for p in free if not p.is_dqs], key=lambda p: p.depth(edge, self.package))
            masks = [data.pop()] if todo["dm"] else []      # DM is the least critical: deepest ball
        for s in todo["dqs"]:
            board.place(s, next(p for p in strobes if p.pol == s.pol))
        for s in todo["dm"]:
            board.place(s, masks[0])
        # DQ bits follow the edge. Any order inside the byte is legal, so layout can swap them later.
        data = sorted(data[:len(todo["dq"])], key=lambda p: toward * p.along(edge))
        for s, pin in zip(todo["dq"], data):
            board.place(s, pin)

    def _place_clock(self, board: Board, addr_bank: int, addr_lanes: LaneSet) -> None:
        """System clock on a clock-capable pair in the interface's column, address bank preferred."""
        todo = board.missing(self.clock_signals())
        if not todo:
            return
        column = self.package.column(addr_bank)
        pairs = [pair for b in self.package.io_banks if self.package.column(b) == column
                 for pair in free_pairs(board, b, todo) if pair[0].clock_capable]
        # only sit among the address lanes if the address bus still fits afterwards
        room = sum(len(self._free(board, (addr_bank, t))) for t in addr_lanes)
        if room < len(board.missing(self.addr_signals())) + 2:
            pairs = [(p, n) for p, n in pairs if p.io_bank != addr_bank or p.lane not in addr_lanes]
        if not pairs:
            raise PlanError(f"{self.name}: no free clock-capable pair for sys_clk in the column of bank {addr_bank}")
        # deepest pair first: it is slow, so leave the easy escapes to the address bus
        pair = min(pairs, key=lambda pair: (abs(pair[0].io_bank - addr_bank), -self.cost(pair[0])))
        for s, pin in zip(todo, pair):
            board.place(s, pin)

    def _place_addr(self, board: Board, bank: int, lanes: LaneSet, edge: str, toward: int) -> None:
        todo = board.missing(self.addr_signals())
        if not todo:
            return
        pool = [p for t in lanes for p in self._free(board, (bank, t))]
        if self.opt["addr_near"]:
            x, y = self.opt["addr_near"]
        else:                                                    # where the address block meets the data
            end = max(toward * p.along(edge) for p in pool) * toward
            x, y = {"left": (0, end), "right": (self.package.cols + 1, end),
                    "top": (end, 0), "bottom": (end, self.package.rows + 1)}[edge]
        pool.sort(key=lambda p: math.hypot(p.col - x, p.row - y))
        if todo[0].role == "ck":
            pairs = [(p, n) for p in pool
                     if p.pol == "P" and not p.is_dqs and (n := self.package.partner(p)) and n in pool]
            if not pairs:
                raise PlanError(f"{self.name}: no free P/N pair for CK in bank {bank}")
            for s, pin in zip(todo[:2], pairs[0]):
                board.place(s, pin)
                pool.remove(pin)
        for s, pin in zip(board.missing(todo), pool):
            board.place(s, pin)

    # --------------------------------------------------------------- checking
    def check(self, board: Board) -> list[Finding]:
        out = []

        def err(rule: str, message: str, *ports: str) -> None:
            out.append(self.error(rule, message, *ports, board=board))

        data_lanes = self._check_bytes(board, err)
        addr = self._on_io(board, self.addr_signals())
        for s, p in addr:
            if (p.io_bank, p.lane) in data_lanes and not self._may_join_data(p):
                err("DRAM_ADDR_IN_DATA_LANE", f"{s.port} on {p.ball} sits in lane {lane_name((p.io_bank, p.lane))}, "
                    f"which carries byte {data_lanes[p.io_bank, p.lane]}", s.port)
            elif p.lane is None:
                err("DRAM_ADDR_NO_LANE", f"{s.port} on {p.ball} ({p.func}) is not in a byte lane", s.port)

        core = [(s, p) for s, p in addr if not is_reset(s)]
        addr_banks = {p.io_bank for _, p in core}
        if len(addr_banks) > 1:
            err("DRAM_ADDR_SPLIT", f"address/control is spread over banks {sorted(addr_banks)}; "
                "it must stay in one bank",
                *(s.port for s, _ in core))
        for lane in sorted(data_lanes.keys() | {(p.io_bank, p.lane) for _, p in core}, key=str):
            for other in sorted(self._other_drams(board, lane)):
                err("DRAM_LANE_SHARED", f"lane {lane_name(lane)} also carries signals of {other}; "
                    "two memory controllers cannot share a byte lane")
        if banks := {bank for bank, _ in data_lanes} | addr_banks:
            self._check_banks(banks, addr_banks, err)
            self._check_vrp(banks, board, err)
            self._check_clock(banks, board, err)
        return out

    def _on_io(self, board: Board, signals: list[Signal]) -> list[tuple[Signal, Pin]]:
        """[(signal, pin)] for the signals that sit on an ordinary I/O ball."""
        return [(s, pin) for s in signals if (pin := board.pin(s.port)) and pin.is_io]

    def _may_join_data(self, pin: Pin) -> bool:
        """DDR4: address signals may use the two balls of a data lane that the byte leaves over."""
        return self.ddr4 and pin.lane_pos in LEFT_OVER

    def _check_bytes(self, board: Board, err: Report) -> dict[Lane, int]:
        """Check every byte on its own. Returns {lane: byte}."""
        data_lanes: dict[Lane, int] = {}
        for k in range(self.nbytes):
            placed = self._on_io(board, self.byte_signals(k))
            home = {(p.io_bank, p.lane) for _, p in placed}
            if len(home) > 1:
                err("DRAM_BYTE_SPLIT", f"byte {k} is spread over {', '.join(map(lane_name, sorted(home, key=str)))}; "
                    "DQ, DQS and DM of a byte must share one byte lane", *(s.port for s, _ in placed))
            for lane in home:
                if data_lanes.setdefault(lane, k) != k:
                    err("DRAM_LANE_SHARED", f"bytes {data_lanes[lane]} and {k} both use lane {lane_name(lane)}")
            for s, p in placed:
                self._check_byte_pin(s, p, err)
        return data_lanes

    def _check_byte_pin(self, s: Signal, p: Pin, err: Report) -> None:
        if self.ddr4:
            allowed = POSITIONS[s.role]
            if p.lane_pos not in allowed:
                err("DRAM_LANE_POSITION", f"{s.port} is on N{p.lane_pos} ({p.ball}); {s.role} must use "
                    + "/".join(f"N{n}" for n in allowed), s.port)
        elif s.role == "dqs" and not p.is_dqs:
            err("DRAM_DQS_PIN", f"{s.port} is on {p.ball} ({p.func}); it must use the lane's DQS pair", s.port)

    def _check_banks(self, banks: set[int], addr_banks: set[int], err: Report) -> None:
        first, last = min(banks), max(banks)
        if len({self.package.column(b) for b in banks}) > 1 or last - first != len(banks) - 1:
            err("DRAM_BANKS_NOT_ADJACENT", f"banks {sorted(banks)} must be adjacent and in one I/O column")
        if len(banks) > 3:
            err("DRAM_TOO_MANY_BANKS", f"{len(banks)} banks used; an interface spans at most 3")
        if len(banks) == 3 and addr_banks and addr_banks != {first + 1}:
            err("DRAM_ADDR_NOT_MIDDLE", f"address/control is in bank {sorted(addr_banks)}; "
                f"with three banks it must be the middle one ({first + 1})")
        if self.ddr4 and (bad := [b for b in banks if self.package.bank_type(b) != "HP"]):
            err("DRAM_BANK_TYPE", f"DDR4 needs HP banks; {sorted(bad)} are not")

    def _check_vrp(self, banks: set[int], board: Board, err: Report) -> None:
        if self.opt["dci_cascade"]:
            return
        for bank in sorted(banks):
            used = [p.ball for p in self.package.io_banks[bank] if p.is_vr and p.ball in board.signal_at]
            if used:
                err("DRAM_VRP_USED", f"{', '.join(used)} in bank {bank} is needed for the DCI reference resistor "
                    "(or set dci_cascade: true)", *(board.signal_at[ball].port for ball in used))

    def _check_clock(self, banks: set[int], board: Board, err: Report) -> None:
        columns = {self.package.column(b) for b in banks}
        for s, p in self._on_io(board, self.clock_signals()):
            if self.package.column(p.io_bank) not in columns:
                err("DRAM_SYSCLK_COLUMN", f"{s.port} is in bank {p.io_bank}, outside the interface's I/O column",
                    s.port)
