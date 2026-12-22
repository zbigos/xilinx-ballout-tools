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

    def as_dict(self): return asdict(self)


def diff(port, **kw):
    """Two Signals from a base name: rx[3] -> rx_p[3], rx_n[3]. suffix sets the endings (default _p, _n)."""
    sp, sn = kw.pop("suffix", ("_p", "_n"))
    base, _, idx = port.partition("[")
    idx = "[" + idx if idx else ""
    p, n = base + sp + idx, base + sn + idx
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
        self.design, self.package = design, design.package
        self.ball_of, self.signal_at = {}, {}
        self.reserved = set()        # empty balls that a placed signal needs to stay empty
        self.vcco = dict(design.vcco)

    def place(self, signal, pin):
        if pin.ball in self.signal_at:
            raise PlanError(f"{pin.ball} is needed by both {self.signal_at[pin.ball].port} and {signal.port}")
        self.ball_of[signal.port], self.signal_at[pin.ball] = pin.ball, signal
        if signal.needs_partner and (partner := self.package.partner(pin)):
            self.reserved.add(partner.ball)
        if signal.std and pin.is_io:
            need = iostd.required_vcco(signal.std, signal.dir, signal.diff_term)
            if need is not None: self.vcco.setdefault(pin.bank, need)

    def usable(self, pin):
        """Free for the planner to hand out (VREF, VRN/VRP and configuration pins are kept back)."""
        d = self.design
        return (pin.is_io and pin.ball not in self.signal_at and pin.ball not in d.avoid
                and pin.ball not in self.reserved
                and not pin.is_vr and not (pin.is_vref and pin.bank not in d.internal_vref)
                and (d.use_config_pins or not pin.is_config))

    def accepts(self, bank, signal):
        """Bank type and supply suit this signal."""
        if not iostd.supported(signal.std, self.package.bank_type(bank), signal.dir):
            return False
        need = iostd.required_vcco(signal.std, signal.dir, signal.diff_term)
        return need is None or self.vcco.get(bank, need) == need

    def missing(self, signals):
        """The signals that have no ball yet."""
        return [s for s in signals if s.port not in self.ball_of]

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

    def signals(self): raise NotImplementedError
    def place(self, board): raise NotImplementedError
    def check(self, board): return []

    def error(self, rule, message, *ports, board=None):
        return self._finding("error", rule, message, ports, board)

    def warning(self, rule, message, *ports, board=None):
        return self._finding("warning", rule, message, ports, board)

    def _finding(self, level, rule, message, ports, board):
        balls = tuple(board.ball_of[p] for p in ports if p in board.ball_of) if board else ()
        return Finding(level, rule, f"{self.name}: {message}", tuple(ports), balls)


def free_pairs(board, bank, signals):
    """[(P pin, N pin)] in a bank that can still take this differential signal pair."""
    if not board.accepts(bank, signals[0]): return []
    out = []
    for p in board.package.io_banks[bank]:
        n = board.package.partner(p)
        if p.pol == "P" and n and board.usable(p) and board.usable(n): out.append((p, n))
    return out


def pairs_of(signals):
    """Group a signal list into [(P, N)] and [single]."""
    by_port = {s.port: s for s in signals}
    return ([(s, by_port[s.mate]) for s in signals if s.pol == "P"], [s for s in signals if not s.pol])
