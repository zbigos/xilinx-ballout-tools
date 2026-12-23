"""Everything else: LEDs, UARTs, resets, oscillators, SPI, headers."""
from typing import Any

from ..model import Board, Finding, PlanError, Signal, diff, free_pairs, free_singles, ports_of
from ..package import Package, Pin
from .base import REQUIRED, Block, is_count

SIGNAL_OPTIONS = {"count", "dir", "std", "clock", "diff", "diff_term"}


class Gpio(Block):
    kind = "gpio"
    options = {"signals": REQUIRED, "std": None, "dir": "inout", "banks": None}

    def __init__(self, opts: dict[str, Any], package: Package) -> None:
        super().__init__(opts, package)
        if not isinstance(self.opt["signals"], dict):
            raise ValueError(f"{self.name}: signals must map port names to options, e.g. {{led: 4}}")
        self._signals: list[Signal] = []
        for name, options in self.opt["signals"].items():
            self._signals += self._parse(name, options)

    def _parse(self, name: str, options: Any) -> list[Signal]:
        """The Signals of one entry: a count, a mapping of options, or nothing."""
        if options is None:
            options = {}
        if not isinstance(options, dict):
            options = {"count": options}
        if unknown := set(options) - SIGNAL_OPTIONS:
            raise ValueError(f"{self.name}.{name}: unknown option(s) {sorted(unknown)}; "
                             f"allowed: {sorted(SIGNAL_OPTIONS)}")
        std = options.get("std", self.opt["std"])
        if not std:
            raise ValueError(f"{self.name}.{name}: set std here or on the block")
        clock = bool(options.get("clock"))
        common: dict[str, Any] = dict(
            block=self.name, group=self.name, role="clock" if clock else "gpio", std=std, clock=clock,
            dir=options.get("dir", "in" if clock else self.opt["dir"]), diff_term=bool(options.get("diff_term")))
        ports = [name]
        if "count" in options:
            count = options["count"]
            if not is_count(count):
                raise ValueError(f"{self.name}.{name}: count must be a whole number above 0, not {count!r}")
            ports = [f"{name}[{i}]" for i in range(count)]
        if options.get("diff"):
            return [s for port in ports for s in diff(port, **common)]
        return [Signal(port, **common) for port in ports]

    def signals(self) -> list[Signal]:
        return self._signals

    def place(self, board: Board) -> None:
        todo = ports_of(board.missing(self._signals))
        # clocks, then pairs, then the rest: most constrained first
        for port in sorted(todo, key=lambda port: (not port[0].clock, len(port) == 1)):
            self._place_one(board, port)

    def _place_one(self, board: Board, port: tuple[Signal, ...]) -> None:
        s, is_pair = port[0], len(port) == 2
        banks = self.opt["banks"] or list(self.package.io_banks)
        if unknown := [b for b in banks if b not in self.package.io_banks]:
            raise PlanError(f"{self.name}: no I/O bank {unknown} on {self.package.name}")
        sites = [site for b in banks for site in (free_pairs(board, b, port) if is_pair else free_singles(board, b, s))]
        if s.clock:
            sites = [site for site in sites if site[0].clock_capable and site[0].pol == "P"]
        if not sites:
            raise PlanError(f"{self.name}: no free {'clock-capable ' if s.clock else ''}{s.std} "
                            f"{'pair' if is_pair else 'ball'} for {s.port} in bank(s) {banks}")
        mine = {pin.io_bank for other in self._signals if (pin := board.pin(other.port))}

        def preference(site: tuple[Pin, ...]) -> tuple[bool, bool, bool, float]:
            """Stay in one bank, prefer banks whose supply the board already fixes, spare the clock pins."""
            pin = site[0]
            return (bool(mine) and pin.io_bank not in mine, pin.io_bank not in board.design.vcco,
                    not s.clock and pin.clock_capable is not None, self.cost(pin))

        for signal, pin in zip(port, min(sites, key=preference)):
            board.place(signal, pin)

    def check(self, board: Board) -> list[Finding]:
        return []                # the rules for every design (ballout/checks.py) cover plain I/O
