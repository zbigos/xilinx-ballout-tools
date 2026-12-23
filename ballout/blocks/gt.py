"""Serial transceivers: GTP / GTX / GTH / GTY lanes and their reference clock."""
from functools import cached_property
from typing import Any, NamedTuple

from ..model import Board, Finding, PlanError, Signal, diff
from ..package import Package, Pin
from .base import REQUIRED, Block

LINES = ("txp", "txn", "rxp", "rxn")


class Site(NamedTuple):
    """What a transceiver ball is."""
    quad: int
    number: int                   # channel or reference clock number
    line: str                     # one of LINES, refclkp or refclkn


def parse_site(text: object, what: str) -> tuple[int, int]:
    quad, _, index = str(text).partition(".")
    if not (quad.isdigit() and index.isdigit()):
        raise ValueError(f"{what} {text!r}: write it as QUAD.INDEX, e.g. 216.0")
    return int(quad), int(index)


class Transceivers(Block):
    kind = "gt"
    options = {
        "lanes": REQUIRED,
        "quad": None,             # first quad; more lanes continue in the next ones
        "channels": None,         # explicit order, e.g. ["216.3", "216.2"] (lane 0 first)
        "refclk": "auto",         # auto, "216.1", or none
        "share_refclk": None,     # name of another gt block whose reference clock this one uses
    }

    def __init__(self, opts: dict[str, Any], package: Package) -> None:
        super().__init__(opts, package)
        if not package.gt:
            raise ValueError(f"{self.name}: {package.name} has no transceivers")
        self.lanes = self.opt["lanes"]
        self.channels = [parse_site(c, "channel") for c in self.opt["channels"] or []]
        if self.channels and len(self.channels) != self.lanes:
            raise ValueError(f"{self.name}: channels needs {self.lanes} entries")
        self.has_refclk = not self.opt["share_refclk"] and self.opt["refclk"] not in (None, False, "none")
        kinds = {p.io_type for p in package.pins if p.is_gt}
        self.caption = f"{'/'.join(sorted(kinds))} x{self.lanes}"
        # Quads a reference clock reaches up or down: UG576/UG578 two, UG476 one. GTP (UG482): stay in the quad.
        if package.family != "7series":
            self.reach = 2
        else:
            self.reach = 0 if kinds == {"GTP"} else 1

    # ---------------------------------------------------------------- signals
    @property
    def refclk_ports(self) -> tuple[str, str]:
        owner = self.opt["share_refclk"] or self.name
        return f"{owner}_refclk_p", f"{owner}_refclk_n"

    def lane_signals(self, i: int) -> list[Signal]:
        """[TXP, TXN, RXP, RXN], in the order of LINES."""
        common: dict[str, Any] = dict(block=self.name, role="gt", group=self.name, suffix=("p", "n"))
        return (diff(f"{self.name}_tx[{i}]", dir="out", **common)
                + diff(f"{self.name}_rx[{i}]", dir="in", **common))

    def refclk_signals(self) -> list[Signal]:
        if not self.has_refclk:
            return []
        return diff(f"{self.name}_refclk", block=self.name, role="refclk", dir="in", group=self.name)

    def signals(self) -> list[Signal]:
        return [s for i in range(self.lanes) for s in self.lane_signals(i)] + self.refclk_signals()

    # --------------------------------------------------------------- planning
    def place(self, board: Board) -> None:
        gt = self.package.gt
        lanes = [self.lane_signals(i) for i in range(self.lanes)]
        if any(board.missing(lane) for lane in lanes):
            for (quad, channel), lane in zip(self._choose_channels(board), lanes):
                pins = gt[quad].channels.get(channel) if quad in gt else None
                if not pins:
                    raise PlanError(f"{self.name}: channel {quad}.{channel} does not exist on {self.package.name}")
                for line, s in zip(LINES, lane):
                    if s.port not in board.ball_of:
                        board.place(s, pins[line])
        if board.missing(self.refclk_signals()):
            self._place_refclk(board)

    def _choose_channels(self, board: Board) -> list[tuple[int, int]]:
        """[(quad, channel)] per lane: locked ones stay, the others fill free channels of consecutive quads."""
        if self.channels:
            return self.channels
        gt = self.package.gt
        locked = self._locked_channels(board)
        wanted = self.lanes - len(locked)
        if not wanted:
            return [locked[i] for i in range(self.lanes)]
        clock = self._fixed_refclk_quad(board)
        first_quad = self.opt["quad"]
        best = None
        for start in [first_quad] if first_quad else gt:
            run = self._free_channels(board, start)[:wanted]
            if len(run) < wanted:
                continue
            quads = [quad for quad, _ in [*run, *locked.values()]]
            if clock is not None and any(abs(quad - clock) > self.reach for quad in quads):
                continue
            cost = (max(quads) - min(quads), sum(self.cost(gt[q].channels[c]["txp"]) for q, c in run))
            if best is None or cost < best[0]:
                best = (cost, run)
        if best is None:
            first = f" from quad {first_quad}" if first_quad else ""
            near = f" within reach of the reference clock in quad {clock}" if clock is not None else ""
            raise PlanError(f"{self.name}: no {wanted} free channels in consecutive quads{first}{near}")
        chosen = iter(best[1])
        return [locked.get(i) or next(chosen) for i in range(self.lanes)]

    def _free_channels(self, board: Board, quad: int) -> list[tuple[int, int]]:
        """[(quad, channel)] nobody uses, in this quad and the ones that follow without a gap."""
        out = []
        while quad in self.package.gt:
            channels = self.package.gt[quad].channels
            out += [(quad, c) for c in sorted(channels) if self._is_free(board, channels[c])]
            quad += 1
        return out

    def _is_free(self, board: Board, pins: dict[str, Pin]) -> bool:
        return all(p.ball not in board.signal_at and p.ball not in board.design.avoid for p in pins.values())

    def _locked_channels(self, board: Board) -> dict[int, tuple[int, int]]:
        """{lane: (quad, channel)} dictated by locked balls."""
        out = {}
        for i in range(self.lanes):
            for s in self.lane_signals(i):
                site = self._site(board, s.port)
                if site and site.line in LINES:
                    out[i] = (site.quad, site.number)
        return out

    def _fixed_refclk_quad(self, board: Board) -> int | None:
        """Quad of the reference clock if something already fixes it: a lock, the spec, or the block that owns it."""
        if pin := board.pin(self.refclk_ports[0]):
            return pin.io_bank
        if self.has_refclk and self.opt["refclk"] != "auto":
            return parse_site(self.opt["refclk"], "refclk")[0]
        return None

    def _place_refclk(self, board: Board) -> None:
        gt = self.package.gt
        if self.opt["refclk"] == "auto":
            quad, index = self._closest_refclk(board)
        else:
            quad, index = parse_site(self.opt["refclk"], "refclk")
        pins = gt[quad].refclk.get(index) if quad in gt else None
        if not pins:
            raise PlanError(f"{self.name}: reference clock {quad}.{index} does not exist on {self.package.name}")
        for s, pol in zip(self.refclk_signals(), "pn"):
            board.place(s, pins[pol])

    def _closest_refclk(self, board: Board) -> tuple[int, int]:
        quads = sorted({pin.io_bank for i in range(self.lanes) if (pin := board.pin(self.lane_signals(i)[0].port))})
        middle = quads[len(quads) // 2]
        sites = [(abs(quad - middle), quad, index)
                 for quad, contents in self.package.gt.items() for index, pins in contents.refclk.items()
                 if all(abs(quad - q) <= self.reach for q in quads) and self._is_free(board, pins)]
        if not sites:
            raise PlanError(f"{self.name}: no free reference clock input reaches quads {quads}")
        _, quad, index = min(sites)
        return quad, index

    # --------------------------------------------------------------- checking
    @cached_property
    def _sites(self) -> dict[str, Site]:
        out: dict[str, Site] = {}
        for quad, contents in self.package.gt.items():
            for index, pins in contents.channels.items():
                out |= {p.ball: Site(quad, index, line) for line, p in pins.items()}
            for index, pins in contents.refclk.items():
                out |= {p.ball: Site(quad, index, "refclk" + pol) for pol, p in pins.items()}
        return out

    def _site(self, board: Board, port: str) -> Site | None:
        """What the ball of this port is; None if it has no ball, or not a transceiver one."""
        return self._sites.get(board.ball_of.get(port, ""))

    def check(self, board: Board) -> list[Finding]:
        out: list[Finding] = []
        quads: set[int] = set()
        for i in range(self.lanes):
            homes: set[tuple[int, int]] = set()
            for line, s in zip(LINES, self.lane_signals(i)):
                pin = board.pin(s.port)
                site = self._site(board, s.port)
                if site and site.line == line:
                    homes.add((site.quad, site.number))
                elif pin:
                    out.append(self.error("GT_PIN", f"{s.port} is on {pin.ball} ({pin.func}), which is not a "
                                          f"{line.upper()} pin", s.port, board=board))
            if len(homes) > 1:
                out.append(self.error("GT_LANE_SPLIT", f"lane {i} mixes channels {sorted(homes)}; "
                                      "TX and RX share one channel", *(s.port for s in self.lane_signals(i)),
                                      board=board))
            quads |= {quad for quad, _ in homes}
        return out + self._check_refclk(board, quads)

    def _check_refclk(self, board: Board, quads: set[int]) -> list[Finding]:
        out = []
        for port, pol in zip(self.refclk_ports, "pn"):
            pin = board.pin(port)
            if not pin:
                continue
            site = self._site(board, port)
            if not site or site.line != "refclk" + pol:
                out.append(self.error("GT_REFCLK_PIN", f"{port} is on {pin.ball} ({pin.func}), not a MGTREFCLK "
                                      f"{pol.upper()} pin", port, board=board))
            elif far := sorted(q for q in quads if abs(q - site.quad) > self.reach):
                out.append(self.error("GT_REFCLK_REACH", f"the reference clock in quad {site.quad} does not "
                                      f"reach quad(s) {far} "
                                      f"(limit here: {self.reach} quad(s) away)", port, board=board))
        return out
