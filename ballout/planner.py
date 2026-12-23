"""Turn a design into {port: ball}: locks first, then blocks from least to most freedom."""
from .blocks import PLACE_ORDER
from .blocks.base import Block
from .model import Board, Design, PlanError, Signal
from .package import Package

# Options that tie a block to certain banks, lanes or quads.
SITE_OPTIONS = ("bank", "banks", "addr_bank", "byte_lanes", "quad", "channels")


def plan(design: Design, keep: dict[str, str] | None = None) -> dict[str, str]:
    """`keep` is an earlier {port: ball}: those ports stay put and only the rest is placed."""
    signals = design.signals()
    kept = {port: ball for port, ball in (keep or {}).items() if port in signals}
    for port, ball in kept.items():
        if ball not in design.package.by_ball:
            raise PlanError(f"{port}: {design.package.name} has no ball {ball}")

    board = Board(design)
    fixed = _with_mates(design.package, signals, kept) | _with_mates(design.package, signals, design.locks)
    for port, ball in fixed.items():
        signal, pin = signals[port], design.package.by_ball[ball]
        if (signal.std and not pin.is_io) or (signal.role in ("gt", "refclk") and not pin.is_gt):
            raise PlanError(f"{port} is fixed to {ball} ({pin.func}), which cannot carry it")
        board.place(signal, pin)
    for block in sorted(design.blocks, key=_freedom):
        block.place(board)
    return {port: board.ball_of[port] for port in signals}


def _with_mates(package: Package, signals: dict[str, Signal], pinout: dict[str, str]) -> dict[str, str]:
    """Half of a differential pair fixes the other half."""
    out = dict(pinout)
    for port, ball in pinout.items():
        mate = signals[port].mate
        if mate and mate not in pinout:
            partner = package.partner(package.by_ball[ball])
            if not partner:
                raise PlanError(f"pins: {port} is differential, but {ball} is not half of a pair")
            out[mate] = partner.ball
    return out


def _freedom(block: Block) -> tuple[int, bool, bool]:
    """Sort key, least freedom first. A shared reference clock has to be placed before the lanes that borrow it."""
    opt = block.opt
    tied = any(opt.get(key) for key in SITE_OPTIONS) or opt.get("refclk", "auto") != "auto"
    return PLACE_ORDER.index(block.kind), bool(opt.get("share_refclk")), not tied
