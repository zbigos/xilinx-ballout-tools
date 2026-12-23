"""Shared types: signals, findings, the design, and the board state the planners fill in."""
from dataclasses import asdict, dataclass, field

from . import iostd
from .package import EDGES, Package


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

    def __post_init__(self):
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
    ports: tuple = ()
    balls: tuple = ()

    def as_dict(self):
        return asdict(self)


def diff(port, suffix=("_p", "_n"), **kw):
    """The two Signals of a differential port: rx[3] -> rx_p[3], rx_n[3]."""
    base, bracket, index = port.partition("[")
    p, n = (base + end + bracket + index for end in suffix)
    return [Signal(p, pol="P", mate=n, **kw), Signal(n, pol="N", mate=p, **kw)]


@dataclass
class Design:
    package: Package
    blocks: list                 # Block objects, in spec order
    vcco: dict = field(default_factory=dict)          # {bank: volts} fixed by the board
    internal_vref: set = field(default_factory=set)
    avoid: set = field(default_factory=set)
    locks: dict = field(default_factory=dict)         # {port: ball}
    use_config_pins: bool = False
    title: str = ""

    def signals(self):
        return {s.port: s for b in self.blocks for s in b.signals()}


class Board:
    """Which ball carries which signal, and what that implies for each bank."""

    def __init__(self, design):
        self.design = design
        self.package = design.package
        self.ball_of = {}            # {port: ball}
        self.signal_at = {}          # {ball: Signal}
        self.reserved = set()        # empty balls that a placed signal needs to stay empty
        self.vcco = dict(design.vcco)

    @classmethod
    def from_pinout(cls, design, pinout):
        """Skips the entries that `check` reports as impossible: unknown ports and balls, balls used twice."""
        board, signals = cls(design), design.signals()
        for port, ball in pinout.items():
            pin = design.package.by_ball.get(ball)
            if port in signals and pin and ball not in board.signal_at:
                board.place(signals[port], pin)
        return board

    def place(self, signal, pin):
        if pin.ball in self.signal_at:
            raise PlanError(f"{pin.ball} is needed by both {self.signal_at[pin.ball].port} and {signal.port}")
        self.ball_of[signal.port] = pin.ball
        self.signal_at[pin.ball] = signal
        if signal.needs_partner and (partner := self.package.partner(pin)):
            self.reserved.add(partner.ball)
        if signal.std and pin.is_io:
            need = iostd.required_vcco(signal.std, signal.dir, signal.diff_term)
            if need is not None:
                self.vcco.setdefault(pin.bank, need)

    def usable(self, pin):
        """Free for the planner to hand out (VREF, VRN/VRP and configuration pins are kept back)."""
        if not pin.is_io or pin.is_vr:
            return False
        if pin.ball in self.signal_at or pin.ball in self.reserved or pin.ball in self.design.avoid:
            return False
        if pin.is_vref and pin.bank not in self.design.internal_vref:
            return False
        return self.design.use_config_pins or not pin.is_config

    def accepts(self, bank, signal):
        """Bank type and supply suit this signal."""
        if not iostd.supported(signal.std, self.package.bank_type(bank), signal.dir):
            return False
        need = iostd.required_vcco(signal.std, signal.dir, signal.diff_term)
        return need is None or self.vcco.get(bank, need) == need

    def missing(self, signals):
        """The signals that have no ball yet."""
        return [s for s in signals if s.port not in self.ball_of]

    def placed(self):
        """[(Signal, Pin)] in the order they were placed."""
        return [(s, self.package.by_ball[ball]) for ball, s in self.signal_at.items()]

    def pin(self, port):
        return self.package.by_ball.get(self.ball_of.get(port))


REQUIRED = object()              # marks an option without a default

# What the shared option names must hold, whichever block they appear in.
COUNT_OPTIONS = ("lanes", "width", "addr_bits", "bg_bits", "factor", "bank", "addr_bank", "quad")
LIST_OPTIONS = ("banks", "addr_lanes", "byte_lanes", "addr_near", "channels")


def is_count(value):
    """A whole number above zero. YAML's `true` is not one."""
    return type(value) is int and value > 0


class Block:
    """One interface. Subclasses list their signals, place them, and check a finished pinout.

    `check` must not rely on `place`: it judges pinouts that were edited by hand.
    """
    kind = ""
    caption = ""                 # second line of the label on the ball map
    options = {}                 # {option: default}; REQUIRED marks mandatory ones

    def __init__(self, opts, package):
        common = {"name": REQUIRED, "kind": self.kind, "edge": None, "near": None}
        allowed = common | self.options
        if unknown := set(opts) - set(allowed):
            raise ValueError(f"{self.kind} block: unknown option(s) {sorted(unknown)}; allowed: {sorted(allowed)}")
        self.opt = allowed | opts
        if missing := [k for k, v in self.opt.items() if v is REQUIRED]:
            raise ValueError(f"{self.kind} block {opts.get('name', '?')!r}: missing option(s) {missing}")
        self.name = self.opt["name"]
        self.package = package
        self._check_option_values()

    def _check_option_values(self):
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

    def cost(self, pin):
        """Lower is better: distance to `near`, else depth from `edge`, else depth from the closest edge."""
        if near := self.opt["near"]:
            target = self.package.by_ball[near]
            return ((pin.col - target.col) ** 2 + (pin.row - target.row) ** 2) ** 0.5
        edges = [self.opt["edge"]] if self.opt["edge"] else EDGES
        return min(pin.depth(e, self.package) for e in edges)

    def signals(self):
        raise NotImplementedError

    def place(self, board):
        raise NotImplementedError

    def check(self, board):
        return []

    def error(self, rule, message, *ports, board=None):
        return self._finding("error", rule, message, ports, board)

    def warning(self, rule, message, *ports, board=None):
        return self._finding("warning", rule, message, ports, board)

    def _finding(self, level, rule, message, ports, board):
        balls = tuple(board.ball_of[p] for p in ports if p in board.ball_of) if board else ()
        return Finding(level, rule, f"{self.name}: {message}", tuple(ports), balls)


def free_pairs(board, bank, signals):
    """[(P pin, N pin)] in a bank that can still take this differential signal pair."""
    if not board.accepts(bank, signals[0]):
        return []
    pairs = [(p, board.package.partner(p)) for p in board.package.io_banks[bank] if p.pol == "P"]
    return [(p, n) for p, n in pairs if n and board.usable(p) and board.usable(n)]


def free_singles(board, bank, signal):
    """[(pin,)] in a bank that can still take this single-ended signal: free_pairs() for one ball."""
    if not board.accepts(bank, signal):
        return []
    return [(p,) for p in board.package.io_banks[bank] if board.usable(p)]


def ports_of(signals):
    """Group signals into the tuples that are placed together: (P, N) or (single,)."""
    by_port = {s.port: s for s in signals}
    return [(s, by_port[s.mate]) if s.pol else (s,) for s in signals if s.pol != "N"]
