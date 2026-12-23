"""Byte lanes: how they are named and what may go where. Shared by planning and checking."""
import re

from ...model import Signal

Lane = tuple[int, int | None]           # (bank, 0..3 for T0..T3), or None for a ball outside the lanes
LaneSet = tuple[int, ...]               # lanes of one bank, e.g. (0, 1, 2)

# DDR4: which of N0..N12 in a byte lane carries what (PG150). Address may borrow the two left over.
POSITIONS = {"dm": (0,), "dqs": (6, 7), "dq": (2, 3, 4, 5, 8, 9, 10, 11)}
LEFT_OVER = (1, 12)
LANE_ROLES = ("dq", "dqs", "dm", "ck", "addr")      # tied to the memory controller's byte lanes


def parse_lane(text: object) -> Lane:
    m = re.fullmatch(r"(\d+)[./ ]?T([0-3])", str(text))
    if not m:
        raise ValueError(f"byte lane {text!r}: write it as BANK.T#, e.g. 35.T0")
    return int(m[1]), int(m[2])


def lane_name(lane: Lane) -> str:
    return f"{lane[0]}.T{lane[1]}"


def is_reset(signal: Signal) -> bool:
    """reset_n is slow and static, so it may leave the address bank."""
    return signal.port.endswith("reset_n")
