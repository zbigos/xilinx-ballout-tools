"""The base class of every interface type: its options, its cost function and its findings."""
import math
from abc import ABC, abstractmethod
from typing import Any

from ..model import Board, Finding, Signal
from ..package import EDGES, Package, Pin

REQUIRED: Any = object()         # marks an option without a default

# What the shared option names must hold, whichever block they appear in.
COUNT_OPTIONS = ("lanes", "width", "addr_bits", "bg_bits", "factor", "bank", "addr_bank", "quad")
LIST_OPTIONS = ("banks", "addr_lanes", "byte_lanes", "addr_near", "channels")


def is_count(value: object) -> bool:
    """A whole number above zero. YAML's `true` is not one."""
    return type(value) is int and value > 0


class Block(ABC):
    """One interface. Subclasses list their signals, place them, and check a finished pinout.

    `check` must not rely on `place`: it judges pinouts that were edited by hand.
    """
    kind = ""
    caption = ""                 # second line of the label on the ball map
    options: dict[str, Any] = {} # {option: default}; REQUIRED marks mandatory ones

    def __init__(self, opts: dict[str, Any], package: Package) -> None:
        common = {"name": REQUIRED, "kind": self.kind, "edge": None, "near": None}
        allowed = common | self.options
        if unknown := set(opts) - set(allowed):
            raise ValueError(f"{self.kind} block: unknown option(s) {sorted(unknown)}; allowed: {sorted(allowed)}")
        self.opt: dict[str, Any] = allowed | opts
        if missing := [k for k, v in self.opt.items() if v is REQUIRED]:
            raise ValueError(f"{self.kind} block {opts.get('name', '?')!r}: missing option(s) {missing}")
        self.name: str = self.opt["name"]
        self.package = package
        self._check_option_values()

    def _check_option_values(self) -> None:
        for key, value in self.opt.items():
            if value is None:
                continue
            if key in COUNT_OPTIONS and not is_count(value):
                raise ValueError(f"{self.name}: {key} must be a whole number above 0, not {value!r}")
            if key in LIST_OPTIONS and not isinstance(value, list):
                raise ValueError(f"{self.name}: {key} must be a list, e.g. [{value}]")
        if self.opt["edge"] not in (None, *EDGES):
            raise ValueError(f"{self.name}: edge must be one of {EDGES}")
        if self.opt["near"]:
            self.opt["near"] = self.package.ball_name(self.opt["near"], f"{self.name}: near")

    def cost(self, pin: Pin) -> float:
        """Lower is better: distance to `near`, else depth from `edge`, else depth from the closest edge."""
        if near := self.opt["near"]:
            target = self.package.by_ball[near]
            return math.hypot(pin.col - target.col, pin.row - target.row)
        edges = [self.opt["edge"]] if self.opt["edge"] else EDGES
        return min(pin.depth(e, self.package) for e in edges)

    @abstractmethod
    def signals(self) -> list[Signal]:
        """Every port of the interface, placed or not."""

    @abstractmethod
    def place(self, board: Board) -> None:
        """Give a ball to each signal that has none yet, or raise PlanError."""

    @abstractmethod
    def check(self, board: Board) -> list[Finding]:
        """What breaks the rules of this interface. Abstract, so that a new block cannot pass for lack of a check."""

    def error(self, rule: str, message: str, *ports: str, board: Board | None = None) -> Finding:
        return self._finding("error", rule, message, ports, board)

    def warning(self, rule: str, message: str, *ports: str, board: Board | None = None) -> Finding:
        return self._finding("warning", rule, message, ports, board)

    def _finding(self, level: str, rule: str, message: str, ports: tuple[str, ...], board: Board | None) -> Finding:
        balls = tuple(board.ball_of[p] for p in ports if p in board.ball_of) if board else ()
        return Finding(level, rule, f"{self.name}: {message}", tuple(ports), balls)
