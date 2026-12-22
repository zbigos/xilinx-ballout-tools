"""Turn a design into {port: ball}: locks first, then blocks from least to most freedom."""
from .blocks import PLACE_ORDER
from .model import Board, PlanError


def plan(design, keep=None):
    """`keep` is an earlier {port: ball}: those ports stay put and only the rest is placed."""
    signals = design.signals()
    board = Board(design)
    kept = {p: b for p, b in (keep or {}).items() if p in signals}
    for port, ball in (kept | design.locks).items():
        if port not in signals: raise PlanError(f"pins: {port} is not a port of any block")
        if ball not in design.package.by_ball: raise PlanError(f"pins: {design.package.name} has no ball {ball}")
        board.place(signals[port], design.package.by_ball[ball])
    # half of a differential pair fixes the other half
    for port in list(board.ball_of):
        mate = signals[port].mate
        if mate and mate not in board.ball_of:
            if not (partner := design.package.partner(board.pin(port))):
                raise PlanError(f"pins: {port} is differential, but {board.ball_of[port]} is not half of a pair")
            board.place(signals[mate], partner)
    for block in sorted(design.blocks, key=lambda b: PLACE_ORDER.index(b.kind)): block.place(board)
    return {p: board.ball_of[p] for p in signals}
