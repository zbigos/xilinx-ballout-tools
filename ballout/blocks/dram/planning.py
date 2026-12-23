"""Choose byte lanes and an address bank for a DRAM interface, then hand out the balls."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from itertools import combinations
from statistics import fmean as mean
from typing import TYPE_CHECKING

from ...model import Board, PlanError, Signal, free_pairs
from ...package import Pin
from .lanes import POSITIONS, Lane, LaneSet, is_reset, lane_name

if TYPE_CHECKING:                # only for the type hint: block.py imports this module
    from .block import Dram

BYTE_BALLS = 11         # DQ, DQS and DM: how much a byte weighs against the address bus


def mean_along(pins: list[Pin], edge: str) -> float:
    return mean(p.along(edge) for p in pins)


def place(dram: Dram, board: Board) -> None:
    if not board.missing(dram.signals()):
        return
    byte_lanes, addr_bank, addr_lanes = _choose_lanes(dram, board)
    edge = _edge(dram, byte_lanes)
    addr = _addr_pins(dram, board, addr_bank, addr_lanes)
    data = [p for lane in byte_lanes for p in dram.package.lane(*lane)]
    # +1 or -1: which way the fly-by runs along the edge, from the address block to the last byte
    toward = 1 if mean_along(addr, edge) <= mean_along(data, edge) else -1
    for k, lane in enumerate(byte_lanes):
        _place_byte(dram, board, k, lane, edge, toward)
    _place_clock(dram, board, addr_bank, addr_lanes)
    _place_addr(dram, board, addr_bank, addr_lanes, edge, toward)


def _free(dram: Dram, board: Board, lane: Lane) -> list[Pin]:
    """Balls of a lane that this interface may still take. A lane serves one memory controller only."""
    if dram.other_drams(board, lane):
        return []
    return [p for p in dram.package.lane(*lane) if board.usable(p)]


def _addr_pins(dram: Dram, board: Board, bank: int, lanes: LaneSet) -> list[Pin]:
    """Balls for the address block: those it already holds and the free ones of its lanes."""
    held = [pin for s in dram.addr_signals() if (pin := board.pin(s.port))]
    return held + [p for t in lanes for p in _free(dram, board, (bank, t))]


def _choose_lanes(dram: Dram, board: Board) -> tuple[list[Lane], int, LaneSet]:
    """(byte lanes in byte order, address bank, address lanes) with the lowest total ball cost."""
    fixed = _fixed_lanes(dram, board)
    loose = [k for k in range(dram.nbytes) if k not in fixed]
    lanes: list[Lane] = [(bank, t) for bank in dram.package.io_banks for t in range(4)]
    usable = [lane for lane in lanes
              if loose and lane not in fixed.values() and _fits_byte(dram, board, lane, loose[0])]
    usable.sort(key=lambda lane: _lane_cost(dram, lane))
    started = _started_addr_lanes(dram, board, fixed)
    n_addr = len(dram.addr_signals())
    best = None
    for banks in _bank_sets(dram, board):
        if not {bank for bank, _ in fixed.values()} <= set(banks):
            continue
        for addr_bank, addr_lanes in _addr_choices(dram, board, banks, started):
            taken = {(addr_bank, t) for t in addr_lanes} | started
            if taken & set(fixed.values()):
                continue
            picked = [lane for lane in usable if lane[0] in banks and lane not in taken][:len(loose)]
            if len(picked) < len(loose):
                continue
            addr = _addr_pins(dram, board, addr_bank, addr_lanes)
            cost = (BYTE_BALLS * sum(_lane_cost(dram, lane) for lane in [*picked, *fixed.values()])
                    + n_addr * mean(dram.cost(p) for p in addr))
            has_gap = len(addr_lanes) > 0 and addr_lanes[-1] - addr_lanes[0] >= len(addr_lanes)
            if best is None or (has_gap, cost) < best[0]:
                best = ((has_gap, cost), picked, addr_bank, addr_lanes)
    if best is None:
        hint = " (try other banks, or fewer fixed lanes)" if dram.opt["banks"] or fixed else ""
        raise PlanError(f"{dram.name}: no set of adjacent banks has room for {dram.nbytes} byte lane(s) plus "
                        f"{n_addr} address/control balls in one bank{hint}")
    _, picked, addr_bank, addr_lanes = best
    edge = _edge(dram, [*picked, *fixed.values()])
    _sort_from_address(dram, picked, edge, _addr_pins(dram, board, addr_bank, addr_lanes))
    chosen = fixed | dict(zip(loose, picked))
    return [chosen[k] for k in range(dram.nbytes)], addr_bank, addr_lanes


def _fixed_lanes(dram: Dram, board: Board) -> dict[int, Lane]:
    """{byte: lane} dictated by the byte_lanes option or by balls the byte already holds."""
    out = dict(enumerate(dram.byte_lanes))
    for k in range(dram.nbytes):
        for s in dram.byte_signals(k):
            if pin := board.pin(s.port):
                out[k] = (pin.io_bank, pin.lane)
    return out


def _started_addr_lanes(dram: Dram, board: Board, data_lanes: dict[int, Lane]) -> set[Lane]:
    """Lanes that already hold address balls. A ball on N1 or N12 of a data lane does not claim that lane."""
    out = set()
    for s in dram.addr_signals():
        pin = board.pin(s.port)
        if pin and not (dram.may_join_data(pin) and (pin.io_bank, pin.lane) in data_lanes.values()):
            out.add((pin.io_bank, pin.lane))
    return out


def _bank_sets(dram: Dram, board: Board) -> list[list[int]]:
    """Candidate groups of one to three adjacent banks in one I/O column."""
    ok = [b for b in dram.package.io_banks
          if board.accepts(b, dram.addr_signals()[2]) and (not dram.ddr4 or dram.package.bank_type(b) == "HP")]
    if wanted := dram.opt["banks"]:
        if bad := [b for b in wanted if b not in ok]:
            raise PlanError(f"{dram.name}: bank(s) {bad} cannot run {dram.addr_std} "
                            "(missing on this package, wrong bank type, or another VCCO)")
        ok = [b for b in ok if b in wanted]
    runs = [ok[i:i + n] for n in (1, 2, 3) for i in range(len(ok) - n + 1)]
    return [r for r in runs if r[-1] - r[0] == len(r) - 1 and len({dram.package.column(b) for b in r}) == 1]


def _addr_choices(dram: Dram, board: Board, banks: list[int], started: set[Lane]) -> list[tuple[int, LaneSet]]:
    """[(bank, lanes)] with room for the address signals that still need a ball."""
    todo = board.missing(dram.addr_signals())
    held = {pin.io_bank for s in dram.addr_signals() if not is_reset(s) and (pin := board.pin(s.port))}
    out = []
    for bank in banks:
        if len(banks) == 3 and bank != banks[1]:
            continue
        if dram.opt["addr_bank"] not in (None, bank) or not held <= {bank}:
            continue
        for lanes in _addr_lane_sets(dram, bank, started) if todo else [()]:
            if sum(len(_free(dram, board, (bank, t))) for t in lanes) >= len(todo):
                out.append((bank, lanes))
    return out


def _addr_lane_sets(dram: Dram, bank: int, started: set[Lane]) -> list[LaneSet]:
    if wanted := dram.opt["addr_lanes"]:
        return [tuple(sorted(wanted))]
    sets = [lanes for n in (1, 2, 3, 4) for lanes in combinations(range(4), n)]
    return [lanes for lanes in sets if {t for b, t in started if b == bank} <= set(lanes)]


def _fits_byte(dram: Dram, board: Board, lane: Lane, k: int) -> bool:
    todo = Counter(s.role for s in board.missing(dram.byte_signals(k)))
    free = _free(dram, board, lane)
    if dram.ddr4:
        return all(todo[role] <= sum(p.lane_pos in POSITIONS[role] for p in free) for role in POSITIONS)
    strobes = sum(p.is_dqs for p in free)
    return todo["dqs"] <= strobes and todo["dq"] + todo["dm"] <= len(free) - strobes


def _lane_cost(dram: Dram, lane: Lane) -> float:
    return mean(dram.cost(p) for p in dram.package.lane(*lane))


def _sort_from_address(dram: Dram, lanes: list[Lane], edge: str, addr: list[Pin]) -> None:
    """Bytes run along the edge, starting at the address end (the fly-by order)."""
    if not lanes:
        return

    def where(lane: Lane) -> float:
        return mean_along(dram.package.lane(*lane), edge)

    lanes.sort(key=where)
    start = mean_along(addr, edge)
    if abs(where(lanes[-1]) - start) < abs(where(lanes[0]) - start):
        lanes.reverse()


def _edge(dram: Dram, lanes: list[Lane]) -> str:
    return dram.opt["edge"] or dram.package.side([p for lane in lanes for p in dram.package.lane(*lane)])


def _place_byte(dram: Dram, board: Board, k: int, lane: Lane, edge: str, toward: int) -> None:
    if not _fits_byte(dram, board, lane, k):
        raise PlanError(f"{dram.name}: byte {k} does not fit in lane {lane_name(lane)}")
    todo = defaultdict(list)
    for s in board.missing(dram.byte_signals(k)):
        todo[s.role].append(s)
    free = _free(dram, board, lane)
    if dram.ddr4:
        strobes = [p for p in free if p.lane_pos in POSITIONS["dqs"]]
        masks = [p for p in free if p.lane_pos in POSITIONS["dm"]]
        data = [p for p in free if p.lane_pos in POSITIONS["dq"]]
    else:
        strobes = [p for p in free if p.is_dqs]
        data = sorted([p for p in free if not p.is_dqs], key=lambda p: p.depth(edge, dram.package))
        masks = [data.pop()] if todo["dm"] else []      # DM is the least critical: deepest ball
    for s in todo["dqs"]:
        board.place(s, next(p for p in strobes if p.pol == s.pol))
    for s in todo["dm"]:
        board.place(s, masks[0])
    # DQ bits follow the edge. Any order inside the byte is legal, so layout can swap them later.
    data = sorted(data[:len(todo["dq"])], key=lambda p: toward * p.along(edge))
    for s, pin in zip(todo["dq"], data):
        board.place(s, pin)


def _place_clock(dram: Dram, board: Board, addr_bank: int, addr_lanes: LaneSet) -> None:
    """System clock on a clock-capable pair in the interface's column, address bank preferred."""
    todo = board.missing(dram.clock_signals())
    if not todo:
        return
    column = dram.package.column(addr_bank)
    pairs = [pair for b in dram.package.io_banks if dram.package.column(b) == column
             for pair in free_pairs(board, b, todo) if pair[0].clock_capable]
    # only sit among the address lanes if the address bus still fits afterwards
    room = sum(len(_free(dram, board, (addr_bank, t))) for t in addr_lanes)
    if room < len(board.missing(dram.addr_signals())) + 2:
        pairs = [(p, n) for p, n in pairs if p.io_bank != addr_bank or p.lane not in addr_lanes]
    if not pairs:
        raise PlanError(f"{dram.name}: no free clock-capable pair for sys_clk in the column of bank {addr_bank}")
    # deepest pair first: it is slow, so leave the easy escapes to the address bus
    pair = min(pairs, key=lambda pair: (abs(pair[0].io_bank - addr_bank), -dram.cost(pair[0])))
    for s, pin in zip(todo, pair):
        board.place(s, pin)


def _place_addr(dram: Dram, board: Board, bank: int, lanes: LaneSet, edge: str, toward: int) -> None:
    todo = board.missing(dram.addr_signals())
    if not todo:
        return
    pool = [p for t in lanes for p in _free(dram, board, (bank, t))]
    if dram.opt["addr_near"]:
        x, y = dram.opt["addr_near"]
    else:                                                    # where the address block meets the data
        end = max(toward * p.along(edge) for p in pool) * toward
        x, y = {"left": (0, end), "right": (dram.package.cols + 1, end),
                "top": (end, 0), "bottom": (end, dram.package.rows + 1)}[edge]
    pool.sort(key=lambda p: math.hypot(p.col - x, p.row - y))
    if todo[0].role == "ck":
        pairs = [(p, n) for p in pool
                 if p.pol == "P" and not p.is_dqs and (n := dram.package.partner(p)) and n in pool]
        if not pairs:
            raise PlanError(f"{dram.name}: no free P/N pair for CK in bank {bank}")
        for s, pin in zip(todo[:2], pairs[0]):
            board.place(s, pin)
            pool.remove(pin)
    for s, pin in zip(board.missing(todo), pool):
        board.place(s, pin)
