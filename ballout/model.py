"""Shared types: signals, findings, the design, and the board state the planners fill in."""
import math
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from . import iostd
from .package import EDGES, Package, Pin


class PlanError(Exception):
    """The spec cannot be satisfied. The message says what to change."""


@dataclass(frozen=True)
class Signal:
    port: str
    block: str
    role: str                    # dq, dqs, dm, ck, addr, sysclk, gt, refclk, data, clock, gpio, config
    dir: str                     # in, out, inout
    std: str | None = None       # None for transceiver and fixed configuration pins
    pol: str | None = None       # P / N for differential ports
    mate: str | None = None      # port name of the other half
    group: str | None = None     # drawn as one region, e.g. "byte 0"
    clock: bool = False          # must sit on a clock-capable pin
    diff_term: bool = False
    needs_partner: bool = False  # uses the logic behind the pair's other ball, which must stay empty

    def __post_init__(self) -> None:
        if self.dir not in ("in", "out", "inout"):
            raise ValueError(f"{self.port}: dir must be in, out or inout, not {self.dir!r}")
        if self.std and iostd.get(self.std).diff != bool(self.pol):
            kind, setting = ("single-ended", "false") if self.pol else ("differential", "true")
            raise ValueError(f"{self.port}: {self.std} is a {kind} standard; set diff: {setting} or change std")


@dataclass(frozen=True)
class Finding:
    level: str                   # error, warning
    rule: str
    message: str
    ports: tuple[str, ...] = ()
    balls: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def diff(port: str, suffix: tuple[str, str] = ("_p", "_n"), **kw: Any) -> list[Signal]:
    """The two Signals of a differential port: rx[3] -> rx_p[3], rx_n[3]."""
    base, bracket, index = port.partition("[")
    p, n = (base + end + bracket + index for end in suffix)
    return [Signal(p, pol="P", mate=n, **kw), Signal(n, pol="N", mate=p, **kw)]


@dataclass
class Design:
    package: Package
    blocks: list["Block"]                                       # in spec order
    vcco: dict[int, float] = field(default_factory=dict)        # {bank: volts} fixed by the board
    internal_vref: set[int] = field(default_factory=set)        # banks
    avoid: set[str] = field(default_factory=set)                # balls
    locks: dict[str, str] = field(default_factory=dict)         # {port: ball}
    use_config_pins: bool = False
    title: str = ""

    def signals(self) -> dict[str, Signal]:
        return {s.port: s for b in self.blocks for s in b.signals()}


class Board:
    """Which ball carries which signal, and what that implies for each bank."""

    def __init__(self, design: Design) -> None:
        self.design = design
        self.package = design.package
        self.ball_of: dict[str, str] = {}            # {port: ball}
        self.signal_at: dict[str, Signal] = {}       # {ball: signal}
        self.reserved: set[str] = set()              # empty balls that a placed signal needs to stay empty
        self.vcco = dict(design.vcco)

    @classmethod
    def from_pinout(cls, design: Design, pinout: dict[str, str]) -> "Board":
        """Skips the entries that `check` reports as impossible: unknown ports and balls, balls used twice."""
        board, signals = cls(design), design.signals()
        for port, ball in pinout.items():
            pin = design.package.by_ball.get(ball)
            if port in signals and pin and ball not in board.signal_at:
                board.place(signals[port], pin)
        return board

    def place(self, signal: Signal, pin: Pin) -> None:
        if pin.ball in self.signal_at:
            raise PlanError(f"{pin.ball} is needed by both {self.signal_at[pin.ball].port} and {signal.port}")
        self.ball_of[signal.port] = pin.ball
        self.signal_at[pin.ball] = signal
        if signal.needs_partner and (partner := self.package.partner(pin)):
            self.reserved.add(partner.ball)
        if signal.std and pin.is_io:
            need = iostd.required_vcco(signal.std, signal.dir, signal.diff_term)
            if need is not None:
                self.vcco.setdefault(pin.io_bank, need)

    def usable(self, pin: Pin) -> bool:
        """Free for the planner to hand out (VREF, VRN/VRP and configuration pins are kept back)."""
        if not pin.is_io or pin.is_vr:
            return False
        if pin.ball in self.signal_at or pin.ball in self.reserved or pin.ball in self.design.avoid:
            return False
        if pin.is_vref and pin.bank not in self.design.internal_vref:
            return False
        return self.design.use_config_pins or not pin.is_config

    def accepts(self, bank: int, signal: Signal) -> bool:
        """Bank type and supply suit this signal."""
        if not iostd.supported(signal.std, self.package.bank_type(bank), signal.dir):
            return False
        need = iostd.required_vcco(signal.std, signal.dir, signal.diff_term)
        return need is None or self.vcco.get(bank, need) == need

    def missing(self, signals: Iterable[Signal]) -> list[Signal]:
        """The signals that have no ball yet."""
        return [s for s in signals if s.port not in self.ball_of]

    def placed(self) -> list[tuple[Signal, Pin]]:
        """[(Signal, Pin)] in the order they were placed."""
        return [(s, self.package.by_ball[ball]) for ball, s in self.signal_at.items()]

    def pin(self, port: str | None) -> Pin | None:
        """Where a port sits, or None if it has no ball."""
        ball = self.ball_of.get(port) if port else None
        return self.package.by_ball[ball] if ball else None


REQUIRED: Any = object()         # marks an option without a default

# What the shared option names must hold, whichever block they appear in.
COUNT_OPTIONS = ("lanes", "width", "addr_bits", "bg_bits", "factor", "bank", "addr_bank", "quad")
LIST_OPTIONS = ("banks", "addr_lanes", "byte_lanes", "addr_near", "channels")


def is_count(value: object) -> bool:
    """A whole number above zero. YAML's `true` is not one."""
    return type(value) is int and value > 0


class Block:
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

    def signals(self) -> list[Signal]:
        raise NotImplementedError

    def place(self, board: Board) -> None:
        raise NotImplementedError

    def check(self, board: Board) -> list[Finding]:
        return []

    def error(self, rule: str, message: str, *ports: str, board: Board | None = None) -> Finding:
        return self._finding("error", rule, message, ports, board)

    def warning(self, rule: str, message: str, *ports: str, board: Board | None = None) -> Finding:
        return self._finding("warning", rule, message, ports, board)

    def _finding(self, level: str, rule: str, message: str, ports: tuple[str, ...], board: Board | None) -> Finding:
        balls = tuple(board.ball_of[p] for p in ports if p in board.ball_of) if board else ()
        return Finding(level, rule, f"{self.name}: {message}", tuple(ports), balls)


def free_pairs(board: Board, bank: int, signals: Sequence[Signal]) -> list[tuple[Pin, Pin]]:
    """[(P pin, N pin)] in a bank that can still take this differential signal pair."""
    if not board.accepts(bank, signals[0]):
        return []
    pairs = [(p, board.package.partner(p)) for p in board.package.io_banks[bank] if p.pol == "P"]
    return [(p, n) for p, n in pairs if n and board.usable(p) and board.usable(n)]


def free_singles(board: Board, bank: int, signal: Signal) -> list[tuple[Pin]]:
    """[(pin,)] in a bank that can still take this single-ended signal: free_pairs() for one ball."""
    if not board.accepts(bank, signal):
        return []
    return [(p,) for p in board.package.io_banks[bank] if board.usable(p)]


def ports_of(signals: list[Signal]) -> list[tuple[Signal, ...]]:
    """Group signals into the tuples that are placed together: (P, N) or (single,)."""
    by_port = {s.port: s for s in signals}
    return [(s, by_port[s.mate]) if s.mate else (s,) for s in signals if s.pol != "N"]
