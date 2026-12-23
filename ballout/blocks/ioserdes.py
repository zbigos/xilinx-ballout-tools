"""Source-synchronous parallel links on ordinary I/O: LVDS lanes through ISERDES / OSERDES."""
from collections.abc import Sequence
from typing import Any

from ..model import Board, Finding, PlanError, Signal, diff, free_pairs, free_singles, ports_of
from ..package import Package, Pin
from .base import REQUIRED, Block

# (family is 7 series, rate) -> legal serialisation factors
FACTORS = {(True, "ddr"): (4, 6, 8, 10, 14), (True, "sdr"): (2, 3, 4, 5, 6, 7, 8),
           (False, "ddr"): (4, 8), (False, "sdr"): (2, 4)}


class IoSerdes(Block):
    kind = "ioserdes"
    options = {
        "dir": REQUIRED, "lanes": REQUIRED, "std": REQUIRED,
        "factor": 8, "rate": "ddr", "diff": True, "diff_term": False,
        "clock": True,            # forwarded clock alongside the data
        "clocking": "bufio",      # rx: bufio = clock and data in one bank; mmcm = data may sit elsewhere
        "bank": None,
    }

    def __init__(self, opts: dict[str, Any], package: Package) -> None:
        super().__init__(opts, package)
        o = self.opt
        for key, choices in (("dir", ("rx", "tx")), ("clocking", ("bufio", "mmcm")), ("rate", ("ddr", "sdr"))):
            if o[key] not in choices:
                raise ValueError(f"{self.name}: {key} must be {' or '.join(choices)}")
        legal = FACTORS[package.family == "7series", o["rate"]]
        if o["factor"] not in legal:
            raise ValueError(f"{self.name}: factor {o['factor']} is not possible in {o['rate'].upper()}; "
                             f"use one of {legal}")
        self.rx = o["dir"] == "rx"
        self.caption = f"ISERDES 1:{o['factor']}" if self.rx else f"OSERDES {o['factor']}:1"
        # A single-ended lane above 1:8 also uses the SERDES behind the partner ball.
        self.needs_partner = o["factor"] > 8 and not o["diff"]

    def signals(self) -> list[Signal]:
        common: dict[str, Any] = dict(
            block=self.name, group=self.name, std=self.opt["std"], dir="in" if self.rx else "out",
            diff_term=bool(self.rx and self.opt["diff_term"]))
        lanes = [f"{self.name}[{i}]" for i in range(self.opt["lanes"])]
        clocks = [f"{self.name}_clk"] if self.opt["clock"] else []
        if self.opt["diff"]:
            return ([s for port in clocks for s in diff(port, role="clock", clock=self.rx, **common)]
                    + [s for port in lanes for s in diff(port, role="data", **common)])
        return ([Signal(port, role="clock", clock=self.rx, **common) for port in clocks]
                + [Signal(port, role="data", needs_partner=self.needs_partner, **common) for port in lanes])

    # --------------------------------------------------------------- planning
    def place(self, board: Board) -> None:
        todo = board.missing(self.signals())
        if not todo:
            return
        if self.opt["bank"]:
            banks = [self.opt["bank"]]
        else:
            in_use = {pin.io_bank for s in self.signals() if (pin := board.pin(s.port))}
            banks = sorted(in_use) or list(self.package.io_banks)
        plans = [placement for b in banks if (placement := self._fit(board, b, todo))]
        if not plans:
            clock = " including a clock-capable pair" if self.rx and self.opt["clock"] else ""
            raise PlanError(f"{self.name}: no bank ({', '.join(map(str, banks))}) has {len(todo)} free "
                            f"{self.opt['std']} balls{clock}; free a bank, relax VCCO, "
                            "or split the link into two blocks")
        for s, pin in min(plans, key=lambda placement: sum(self.cost(pin) for _, pin in placement)):
            board.place(s, pin)

    def _fit(self, board: Board, bank: int, todo: list[Signal]) -> list[tuple[Signal, Pin]] | None:
        """[(signal, pin)] for this bank, or None. The clock picks first, lanes then run along the edge."""
        if bank not in self.package.io_banks:
            raise PlanError(f"{self.name}: no I/O bank {bank} on {self.package.name}")
        if self.package.bank_type(bank) == "HD":
            return None
        ports = ports_of(todo)
        clocks = [port for port in ports if port[0].role == "clock"]
        lanes = [port for port in ports if port[0].role == "data"]
        sites = sorted(self._sites(board, bank, todo), key=lambda site: self.cost(site[0]))
        out: list[tuple[Signal, Pin]] = []
        for port in clocks:
            site = next((s for s in sites if not self.rx or (s[0].clock_capable and s[0].pol == "P")), None)
            if not site:
                return None
            sites.remove(site)
            out += zip(port, site)
        if self.rx:                      # spare the clock pins
            sites.sort(key=lambda site: site[0].clock_capable is not None)
        if len(sites) < len(lanes):
            return None
        chosen = sites[:len(lanes)]
        edge = self.opt["edge"] or self.package.side([site[0] for site in chosen] or [out[0][1]])
        chosen.sort(key=lambda site: (site[0].along(edge), site[0].depth(edge, self.package)))
        for port, site in zip(lanes, chosen):
            out += zip(port, site)
        return out

    def _sites(self, board: Board, bank: int, todo: list[Signal]) -> Sequence[tuple[Pin, ...]]:
        """Free places for one lane each: (P, N) for a differential one, (ball,) for a single-ended one."""
        if self.opt["diff"]:
            return free_pairs(board, bank, todo)
        if self.needs_partner:
            return [(p,) for p, _ in free_pairs(board, bank, todo)]
        return [site for site in free_singles(board, bank, todo[0]) if site[0].lane is not None]

    # --------------------------------------------------------------- checking
    def check(self, board: Board) -> list[Finding]:
        out = []
        placed = [(s, pin) for s in self.signals() if (pin := board.pin(s.port)) and pin.is_io]
        if hd := [s.port for s, pin in placed if pin.io_type == "HD"]:
            out.append(self.error("IOSERDES_HD_BANK", "HD banks have no ISERDES/OSERDES", *hd, board=board))
        out += self._check_spread(board, placed)
        if self.needs_partner:
            for s, pin in placed:
                partner = self.package.partner(pin)
                if s.role == "data" and (not partner or partner.ball in board.signal_at):
                    ball = partner.ball if partner else "a partner ball"
                    out.append(self.error("IOSERDES_WIDTH", f"{s.port} at 1:{self.opt['factor']} needs the SERDES "
                                          f"behind {ball}, so that ball must stay unused", s.port, board=board))
        return out

    def _check_spread(self, board: Board, placed: list[tuple[Signal, Pin]]) -> list[Finding]:
        """How far the lanes sit from their clock, or from each other if the clock does not matter."""
        banks = {pin.io_bank for _, pin in placed}
        clock = next((pin.io_bank for s, pin in placed if s.role == "clock"), None)
        if not self.rx or clock is None:
            if len(banks) < 2:
                return []
            return [self.warning("IOSERDES_SPREAD", f"lanes are spread over banks {sorted(banks)}; "
                                 "expect more lane-to-lane skew")]
        away = [s.port for s, pin in placed if pin.io_bank != clock]
        if away and self.opt["clocking"] == "bufio":
            return [self.error("IOSERDES_CLOCK_BANK", f"the clock is in bank {clock} but data is also in "
                               f"{sorted(banks - {clock})}; a regional I/O clock only reaches its own bank "
                               "(move the lanes, or set clocking: mmcm)", *away, board=board)]
        column = self.package.column
        far = sorted(b for b in banks if column(b) != column(clock) or abs(b - clock) > 1)
        if not far:
            return []
        return [self.warning("IOSERDES_CLOCK_FAR", f"data in bank(s) {far} is far from the clock in bank {clock}")]
