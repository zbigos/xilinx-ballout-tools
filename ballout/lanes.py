"""Describe the byte lanes (DQ groups) of a part: which balls each one offers a DRAM byte, and whether one fits."""
from typing import Any

from .blocks.dram.lanes import POSITIONS
from .model import Board
from .package import Pin

COLUMNS = ["lane", "type", "side", "dqs", "dm", "dq", "spare", "byte", "used_by"]


def lane_table(board: Board, bank: int | None = None) -> list[dict[str, Any]]:
    """One row per byte lane, in bank order. Balls are listed whether or not they are free."""
    package = board.package
    if bank is not None and bank not in package.io_banks:
        raise ValueError(f"no I/O bank {bank} on {package.name}")
    rows = []
    for number in [bank] if bank is not None else package.io_banks:
        for t in range(4):
            if pins := package.lane(number, t):
                rows.append(_describe(board, number, t, pins))
    return rows


def _describe(board: Board, bank: int, t: int, pins: list[Pin]) -> dict[str, Any]:
    roles = _roles(pins)
    users = {board.signal_at[p.ball].block for p in pins if p.ball in board.signal_at}
    return dict(
        lane=f"{bank}.T{t}", bank=bank, type=board.package.bank_type(bank), side=board.package.side(pins),
        **{role: [p.ball for p in members] for role, members in roles.items()},
        byte=_verdict(board, bank, roles), used_by=sorted(users))


def _roles(pins: list[Pin]) -> dict[str, list[Pin]]:
    """{role: pins} for a DRAM byte. On 7 series DM may take any DQ ball, so `dm` is empty there."""
    if any(p.lane_pos is not None for p in pins):
        roles = {role: [p for p in pins if p.lane_pos in POSITIONS[role]] for role in ("dqs", "dm", "dq")}
    else:
        dqs = [p for p in pins if p.is_dqs]
        roles = {"dqs": dqs, "dm": [], "dq": [p for p in pins if not p.is_dqs and not p.is_vref]}
    taken = [p for members in roles.values() for p in members]
    return roles | {"spare": [p for p in pins if p not in taken]}


def _verdict(board: Board, bank: int, roles: dict[str, list[Pin]]) -> str:
    """Whether a DRAM byte can still go here: yes, no DM, or why not."""
    ddr4 = board.package.family != "7series"
    if ddr4 and board.package.bank_type(bank) != "HP":
        return "no: DDR4 needs an HP bank"
    free = {role: [p for p in pins if board.usable(p)] for role, pins in roles.items()}
    if len(free["dqs"]) < 2:
        return "no: DQS pair not free"
    if len(free["dq"]) < 8:
        return f"no: {len(free['dq'])} of 8 DQ balls free"
    has_dm = bool(free["dm"]) if ddr4 else len(free["dq"]) > 8
    return "yes" if has_dm else "yes, without DM"
