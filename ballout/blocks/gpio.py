"""Everything else: LEDs, UARTs, resets, oscillators, SPI, headers."""
from ..model import REQUIRED, Block, PlanError, Signal, diff, free_pairs, is_count, pairs_of

SIGNAL_OPTIONS = {"count", "dir", "std", "clock", "diff", "diff_term"}


class Gpio(Block):
    kind = "gpio"
    options = {"signals": REQUIRED, "std": None, "dir": "inout", "banks": None}

    def __init__(self, opts, package):
        super().__init__(opts, package)
        self._signals = []
        if not isinstance(self.opt["signals"], dict):
            raise ValueError(f"{self.name}: signals must map port names to options, e.g. {{led: 4}}")
        for name, o in self.opt["signals"].items():
            if o is None:
                o = {}
            if not isinstance(o, dict):
                o = {"count": o}
            if "count" in o and not is_count(o["count"]):
                raise ValueError(f"{self.name}.{name}: count must be a whole number above 0, not {o['count']!r}")
            if bad := set(o) - SIGNAL_OPTIONS:
                raise ValueError(f"{self.name}.{name}: unknown option(s) {sorted(bad)}; allowed: {sorted(SIGNAL_OPTIONS)}")
            std = o.get("std", self.opt["std"])
            if not std: raise ValueError(f"{self.name}.{name}: set std here or on the block")
            clock = bool(o.get("clock"))
            kw = dict(block=self.name, role="clock" if clock else "gpio", dir=o.get("dir", "in" if clock else self.opt["dir"]),
                      std=std, clock=clock, group=self.name, diff_term=bool(o.get("diff_term")))
            for port in [f"{name}[{i}]" for i in range(o["count"])] if "count" in o else [name]:
                self._signals += diff(port, **kw) if o.get("diff") else [Signal(port, **kw)]

    def signals(self): return self._signals

    def place(self, board):
        todo = [s for s in self._signals if s.port not in board.ball_of]
        pairs, singles = pairs_of(todo)
        # clocks, then pairs, then the rest: most constrained first
        for item in sorted(pairs + [(s,) for s in singles], key=lambda i: (not i[0].clock, len(i) == 1)):
            self._place_one(board, item)

    def _place_one(self, board, item):
        s = item[0]
        banks = self.opt["banks"] or list(self.package.io_banks)
        if missing := [b for b in banks if b not in self.package.io_banks]:
            raise PlanError(f"{self.name}: no I/O bank {missing} on {self.package.name}")
        mine = {board.pin(x.port).bank for x in self._signals if board.pin(x.port)}
        sites = []
        for b in banks:
            if len(item) == 2: sites += free_pairs(board, b, item)
            elif board.accepts(b, s): sites += [(p,) for p in self.package.io_banks[b] if board.usable(p)]
        if s.clock: sites = [x for x in sites if x[0].clock_capable and x[0].pol == "P"]
        if not sites:
            raise PlanError(f"{self.name}: no free {'clock-capable ' if s.clock else ''}{s.std} "
                            f"{'pair' if len(item) == 2 else 'ball'} for {s.port} in bank(s) {banks}")
        fixed = board.design.vcco
        # stay in one bank, prefer banks whose supply the board already fixes, spare clock pins
        site = min(sites, key=lambda x: (x[0].bank not in mine if mine else False, x[0].bank not in fixed,
                                         not s.clock and x[0].clock_capable is not None, self.cost(x[0])))
        for sig, pin in zip(item, site): board.place(sig, pin)
