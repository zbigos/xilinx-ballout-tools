"""Judge the pinout of a DRAM interface. Works from the balls alone and must never use planning.py."""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ...model import Board, Finding, Signal
from ...package import Pin
from .lanes import POSITIONS, Lane, is_reset, lane_name

if TYPE_CHECKING:                # only for the type hint: block.py imports this module
    from .block import Dram

Report = Callable[..., None]       # err(rule, message, *ports)


def check(dram: Dram, board: Board) -> list[Finding]:
    out = []

    def err(rule: str, message: str, *ports: str) -> None:
        out.append(dram.error(rule, message, *ports, board=board))

    data_lanes = _check_bytes(dram, board, err)
    addr = _on_io(board, dram.addr_signals())
    for s, p in addr:
        if (p.io_bank, p.lane) in data_lanes and not dram.may_join_data(p):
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
        for other in sorted(dram.other_drams(board, lane)):
            err("DRAM_LANE_SHARED", f"lane {lane_name(lane)} also carries signals of {other}; "
                "two memory controllers cannot share a byte lane")
    if banks := {bank for bank, _ in data_lanes} | addr_banks:
        _check_banks(dram, banks, addr_banks, err)
        _check_vrp(dram, banks, board, err)
        _check_clock(dram, banks, board, err)
        out += _missing_clock(dram, banks, board)
    return out


def _on_io(board: Board, signals: list[Signal]) -> list[tuple[Signal, Pin]]:
    """[(signal, pin)] for the signals that sit on an ordinary I/O ball."""
    return [(s, pin) for s in signals if (pin := board.pin(s.port)) and pin.is_io]


def _check_bytes(dram: Dram, board: Board, err: Report) -> dict[Lane, int]:
    """Check every byte on its own. Returns {lane: byte}."""
    data_lanes: dict[Lane, int] = {}
    for k in range(dram.nbytes):
        placed = _on_io(board, dram.byte_signals(k))
        home = {(p.io_bank, p.lane) for _, p in placed}
        if len(home) > 1:
            err("DRAM_BYTE_SPLIT", f"byte {k} is spread over {', '.join(map(lane_name, sorted(home, key=str)))}; "
                "DQ, DQS and DM of a byte must share one byte lane", *(s.port for s, _ in placed))
        for lane in home:
            if data_lanes.setdefault(lane, k) != k:
                err("DRAM_LANE_SHARED", f"bytes {data_lanes[lane]} and {k} both use lane {lane_name(lane)}")
        for s, p in placed:
            _check_byte_pin(dram, s, p, err)
    return data_lanes


def _check_byte_pin(dram: Dram, s: Signal, p: Pin, err: Report) -> None:
    if dram.ddr4:
        allowed = POSITIONS[s.role]
        if p.lane_pos not in allowed:
            err("DRAM_LANE_POSITION", f"{s.port} is on N{p.lane_pos} ({p.ball}); {s.role} must use "
                + "/".join(f"N{n}" for n in allowed), s.port)
    elif s.role == "dqs" and not p.is_dqs:
        err("DRAM_DQS_PIN", f"{s.port} is on {p.ball} ({p.func}); it must use the lane's DQS pair", s.port)


def _check_banks(dram: Dram, banks: set[int], addr_banks: set[int], err: Report) -> None:
    first, last = min(banks), max(banks)
    if len({dram.package.column(b) for b in banks}) > 1 or last - first != len(banks) - 1:
        err("DRAM_BANKS_NOT_ADJACENT", f"banks {sorted(banks)} must be adjacent and in one I/O column")
    if len(banks) > 3:
        err("DRAM_TOO_MANY_BANKS", f"{len(banks)} banks used; an interface spans at most 3")
    if len(banks) == 3 and addr_banks and addr_banks != {first + 1}:
        err("DRAM_ADDR_NOT_MIDDLE", f"address/control is in bank {sorted(addr_banks)}; "
            f"with three banks it must be the middle one ({first + 1})")
    if dram.ddr4 and (bad := [b for b in banks if dram.package.bank_type(b) != "HP"]):
        err("DRAM_BANK_TYPE", f"DDR4 needs HP banks; {sorted(bad)} are not")


def _check_vrp(dram: Dram, banks: set[int], board: Board, err: Report) -> None:
    if dram.opt["dci_cascade"]:
        return
    for bank in sorted(banks):
        used = [p.ball for p in dram.package.io_banks[bank] if p.is_vr and p.ball in board.signal_at]
        if used:
            err("DRAM_VRP_USED", f"{', '.join(used)} in bank {bank} is needed for the DCI reference resistor "
                "(or set dci_cascade: true)", *(board.signal_at[ball].port for ball in used))


def _check_clock(dram: Dram, banks: set[int], board: Board, err: Report) -> None:
    columns = {dram.package.column(b) for b in banks}
    for s, p in _on_io(board, dram.clock_signals()):
        if dram.package.column(p.io_bank) not in columns:
            err("DRAM_SYSCLK_COLUMN", f"{s.port} is in bank {p.io_bank}, outside the interface's I/O column",
                s.port)


def _missing_clock(dram: Dram, banks: set[int], board: Board) -> list[Finding]:
    """A warning if no clock input of the design can be the controller's system clock."""
    if dram.clock_signals():
        return []                # _check_clock judges that one
    columns = {dram.package.column(b) for b in banks}
    # the clock of a receiver comes and goes with its sender, so it does not count
    steady = {b.name for b in board.design.blocks if b.kind in ("gpio", "dram")}
    clocks = [(s, p) for s, p in board.placed()
              if s.clock and s.dir == "in" and s.pol != "N" and s.block in steady and p.is_io]
    if any(dram.package.column(p.io_bank) in columns for _, p in clocks):
        return []
    there = [p for b in dram.package.io_banks if dram.package.column(b) in columns for p in dram.package.io_banks[b]]
    pairs = [f"{p.ball}/{n.ball} (bank {p.bank})" for p in there if p.clock_capable and p.pol == "P"
             and (n := dram.package.partner(p)) and board.usable(p) and board.usable(n)]
    elsewhere = "".join(f"; {s.port} is in bank {p.bank}, in another column" for s, p in clocks)
    return [dram.warning("DRAM_NO_SYSCLK", f"no clock input for the memory controller in the I/O column of banks "
                         f"{sorted(banks)}{elsewhere}. Set sys_clk: true, or put a clock on one of the free pairs: "
                         f"{', '.join(pairs) or 'none left'}", *(s.port for s, _ in clocks), board=board)]
