"""Serial transceivers: GTP / GTX / GTH / GTY lanes and their reference clock."""
from functools import cached_property

from ..model import REQUIRED, Block, PlanError, diff

LINES = ("txp", "txn", "rxp", "rxn")


def parse_site(text, what):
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

    def __init__(self, opts, package):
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
    def refclk_ports(self):
        owner = self.opt["share_refclk"] or self.name
        return f"{owner}_refclk_p", f"{owner}_refclk_n"

    def lane_signals(self, i):
        """[TXP, TXN, RXP, RXN], in the order of LINES."""
        common = dict(block=self.name, role="gt", group=self.name, suffix=("p", "n"))
        return (diff(f"{self.name}_tx[{i}]", dir="out", **common)
                + diff(f"{self.name}_rx[{i}]", dir="in", **common))

    def refclk_signals(self):
        if not self.has_refclk:
            return []
        return diff(f"{self.name}_refclk", block=self.name, role="refclk", dir="in", group=self.name)

    def signals(self):
        return [s for i in range(self.lanes) for s in self.lane_signals(i)] + self.refclk_signals()

    # --------------------------------------------------------------- planning
    def place(self, board):
        lanes = [self.lane_signals(i) for i in range(self.lanes)]
        if any(board.missing(lane) for lane in lanes):
            for (quad, channel), lane in zip(self._choose_channels(board), lanes):
                pins = self.package.gt.get(quad, {}).get("channels", {}).get(channel)
                if not pins:
                    raise PlanError(f"{self.name}: channel {quad}.{channel} does not exist on {self.package.name}")
                for line, s in zip(LINES, lane):
                    if s.port not in board.ball_of:
                        board.place(s, pins[line])
        if board.missing(self.refclk_signals()):
            self._place_refclk(board)

    def _choose_channels(self, board):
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
            cost = (max(quads) - min(quads), sum(self.cost(gt[q]["channels"][c]["txp"]) for q, c in run))
            if best is None or cost < best[0]:
                best = (cost, run)
        if best is None:
            start = f" from quad {first_quad}" if first_quad else ""
            near = f" within reach of the reference clock in quad {clock}" if clock is not None else ""
            raise PlanError(f"{self.name}: no {wanted} free channels in consecutive quads{start}{near}")
        run = iter(best[1])
        return [locked.get(i) or next(run) for i in range(self.lanes)]

    def _free_channels(self, board, quad):
        """[(quad, channel)] nobody uses, in this quad and the ones that follow without a gap."""
        out = []
        while quad in self.package.gt:
            channels = self.package.gt[quad]["channels"]
            out += [(quad, c) for c in sorted(channels) if self._is_free(board, channels[c])]
            quad += 1
        return out

    def _is_free(self, board, pins):
        return all(p.ball not in board.signal_at and p.ball not in board.design.avoid for p in pins.values())

    def _locked_channels(self, board):
        """{lane: (quad, channel)} dictated by locked balls."""
        out = {}
        for i in range(self.lanes):
            for s in self.lane_signals(i):
                quad, channel, line = self._site(board, s.port)
                if line in LINES:
                    out[i] = (quad, channel)
        return out

    def _fixed_refclk_quad(self, board):
        """Quad of the reference clock if something already fixes it: a lock, the spec, or the block that owns it."""
        if pin := board.pin(self.refclk_ports[0]):
            return pin.bank
        if self.has_refclk and self.opt["refclk"] != "auto":
            return parse_site(self.opt["refclk"], "refclk")[0]
        return None

    def _place_refclk(self, board):
        gt = self.package.gt
        if self.opt["refclk"] == "auto":
            quad, index = self._closest_refclk(board)
        else:
            quad, index = parse_site(self.opt["refclk"], "refclk")
        pins = gt.get(quad, {}).get("refclk", {}).get(index)
        if not pins:
            raise PlanError(f"{self.name}: reference clock {quad}.{index} does not exist on {self.package.name}")
        for s in self.refclk_signals():
            board.place(s, pins[s.pol.lower()])

    def _closest_refclk(self, board):
        quads = sorted({board.pin(self.lane_signals(i)[0].port).bank for i in range(self.lanes)})
        middle = quads[len(quads) // 2]
        sites = [(abs(quad - middle), quad, index)
                 for quad, contents in self.package.gt.items() for index, pins in contents["refclk"].items()
                 if all(abs(quad - q) <= self.reach for q in quads) and self._is_free(board, pins)]
        if not sites:
            raise PlanError(f"{self.name}: no free reference clock input reaches quads {quads}")
        _, quad, index = min(sites)
        return quad, index

    # --------------------------------------------------------------- checking
    @cached_property
    def _sites(self):
        """{ball: (quad, index, line)}, where line is one of LINES, refclkp or refclkn."""
        out = {}
        for quad, contents in self.package.gt.items():
            for index, pins in contents["channels"].items():
                out |= {p.ball: (quad, index, line) for line, p in pins.items()}
            for index, pins in contents["refclk"].items():
                out |= {p.ball: (quad, index, "refclk" + pol) for pol, p in pins.items()}
        return out

    def _site(self, board, port):
        return self._sites.get(board.ball_of.get(port), (None, None, None))

    def check(self, board):
        out, quads = [], set()
        for i in range(self.lanes):
            homes = set()
            for line, s in zip(LINES, self.lane_signals(i)):
                pin = board.pin(s.port)
                quad, channel, found = self._site(board, s.port)
                if found == line:
                    homes.add((quad, channel))
                elif pin:
                    out.append(self.error("GT_PIN", f"{s.port} is on {pin.ball} ({pin.func}), which is not a "
                                          f"{line.upper()} pin", s.port, board=board))
            if len(homes) > 1:
                out.append(self.error("GT_LANE_SPLIT", f"lane {i} mixes channels {sorted(homes)}; "
                                      "TX and RX share one channel", *(s.port for s in self.lane_signals(i)), board=board))
            quads |= {quad for quad, _ in homes}
        return out + self._check_refclk(board, quads)

    def _check_refclk(self, board, quads):
        out = []
        for port, pol in zip(self.refclk_ports, "pn"):
            pin = board.pin(port)
            if not pin:
                continue
            quad, _, found = self._site(board, port)
            if found != "refclk" + pol:
                out.append(self.error("GT_REFCLK_PIN", f"{port} is on {pin.ball} ({pin.func}), not a MGTREFCLK "
                                      f"{pol.upper()} pin", port, board=board))
            elif far := sorted(q for q in quads if abs(q - quad) > self.reach):
                out.append(self.error("GT_REFCLK_REACH", f"the reference clock in quad {quad} does not reach quad(s) {far} "
                                      f"(limit here: {self.reach} quad(s) away)", port, board=board))
        return out
