"""Serial transceivers: GTP / GTX / GTH / GTY lanes and their reference clock."""
from ..model import REQUIRED, Block, PlanError, Signal

LINES = ("txp", "txn", "rxp", "rxn")


def parse_site(text, what):
    quad, _, index = str(text).partition(".")
    if not (quad.isdigit() and index.isdigit()): raise ValueError(f"{what} {text!r}: write it as QUAD.INDEX, e.g. 216.0")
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
        if not package.gt: raise ValueError(f"{self.name}: {package.name} has no transceivers")
        o = self.opt
        self.lanes = o["lanes"]
        self.channels = [parse_site(c, "channel") for c in o["channels"]] if o["channels"] else None
        if self.channels and len(self.channels) != self.lanes:
            raise ValueError(f"{self.name}: channels needs {self.lanes} entries")
        self.has_refclk = not o["share_refclk"] and o["refclk"] not in (None, False, "none")
        kinds = {p.io_type for p in package.pins if p.is_gt}
        self.caption = f"{'/'.join(sorted(kinds))} x{self.lanes}"
        # Quads a reference clock reaches up or down: UG576/UG578 two, UG476 one. GTP (UG482): stay in the quad.
        self.reach = 2 if package.family != "7series" else 0 if kinds == {"GTP"} else 1

    @property
    def refclk_ports(self):
        owner = self.opt["share_refclk"] or self.name
        return f"{owner}_refclk_p", f"{owner}_refclk_n"

    def lane_signals(self, i):
        kw = dict(block=self.name, role="gt", group=self.name)
        port = lambda line: f"{self.name}_{line}[{i}]"
        return {l: Signal(port(l), dir="out" if l[0] == "t" else "in", pol=l[2].upper(),
                          mate=port(l[:2] + ("n" if l[2] == "p" else "p")), **kw) for l in LINES}

    def signals(self):
        out = [s for i in range(self.lanes) for s in self.lane_signals(i).values()]
        if self.has_refclk:
            p, n = self.refclk_ports
            kw = dict(block=self.name, role="refclk", dir="in", group=self.name)
            out += [Signal(p, pol="P", mate=n, **kw), Signal(n, pol="N", mate=p, **kw)]
        return out

    def _free(self, board, pins): return all(p.ball not in board.signal_at and p.ball not in board.design.avoid for p in pins.values())

    def _locked(self, board):
        """{lane: (quad, channel)} dictated by locked balls."""
        site = {p.ball: (q, c) for q, v in self.package.gt.items() for c, pins in v["channels"].items() for p in pins.values()}
        out = {}
        for i in range(self.lanes):
            for s in self.lane_signals(i).values():
                if board.ball_of.get(s.port) in site: out[i] = site[board.ball_of[s.port]]
        return out

    def _refclk_quad(self, board):
        """Quad of the reference clock if something already fixes it: a lock, the spec, or the block that owns it."""
        if pin := board.pin(self.refclk_ports[0]):
            return pin.bank
        if self.has_refclk and self.opt["refclk"] != "auto":
            return parse_site(self.opt["refclk"], "refclk")[0]
        return None

    def _choose(self, board):
        """[(quad, channel)] per lane: locked ones stay, the others fill free channels of consecutive quads."""
        if self.channels: return self.channels
        gt, locked = self.package.gt, self._locked(board)
        wanted = self.lanes - len(locked)
        if not wanted: return [locked[i] for i in range(self.lanes)]
        free = [(q, c) for q in gt for c in sorted(gt[q]["channels"]) if self._free(board, gt[q]["channels"][c])]
        clock = self._refclk_quad(board)
        starts = [self.opt["quad"]] if self.opt["quad"] else list(gt)
        best = None
        for q0 in starts:
            run = []
            q = q0
            while q in gt and len(run) < wanted:
                run += [s for s in free if s[0] == q]
                q += 1
            run = run[:wanted]
            if len(run) < wanted: continue
            quads = [q for q, _ in [*run, *locked.values()]]
            if clock is not None and any(abs(q - clock) > self.reach for q in quads): continue
            cost = (max(quads) - min(quads), sum(self.cost(gt[q]["channels"][c]["txp"]) for q, c in run))
            if best is None or cost < best[0]: best = (cost, run)
        if not best:
            raise PlanError(f"{self.name}: no {wanted} free channels in consecutive quads"
                            + (f" from quad {self.opt['quad']}" if self.opt["quad"] else "")
                            + (f" within reach of the reference clock in quad {clock}" if clock is not None else ""))
        rest = iter(best[1])
        return [locked.get(i) or next(rest) for i in range(self.lanes)]

    def place(self, board):
        gt = self.package.gt
        if any(s.port not in board.ball_of for i in range(self.lanes) for s in self.lane_signals(i).values()):
            for i, (q, c) in enumerate(self._choose(board)):
                pins = gt.get(q, {}).get("channels", {}).get(c)
                if not pins: raise PlanError(f"{self.name}: channel {q}.{c} does not exist on {self.package.name}")
                for line, s in self.lane_signals(i).items():
                    if s.port not in board.ball_of: board.place(s, pins[line])
        if self.has_refclk and self.refclk_ports[0] not in board.ball_of: self._place_refclk(board)

    def _place_refclk(self, board):
        gt = self.package.gt
        quads = sorted({board.pin(f"{self.name}_txp[{i}]").bank for i in range(self.lanes)})
        middle = quads[len(quads) // 2]
        if self.opt["refclk"] == "auto":
            sites = sorted([(abs(q - middle), q, i) for q in gt for i in gt[q]["refclk"]
                            if all(abs(q - x) <= self.reach for x in quads) and self._free(board, gt[q]["refclk"][i])])
            if not sites: raise PlanError(f"{self.name}: no free reference clock input reaches quads {quads}")
            _, q, i = sites[0]
        else:
            q, i = parse_site(self.opt["refclk"], "refclk")
        pins = gt.get(q, {}).get("refclk", {}).get(i)
        if not pins: raise PlanError(f"{self.name}: reference clock {q}.{i} does not exist on {self.package.name}")
        for s in self.signals():
            if s.role == "refclk": board.place(s, pins[s.pol.lower()])

    def check(self, board):
        out, site = [], {}
        gt = self.package.gt
        for q in gt:
            for c, pins in gt[q]["channels"].items(): site |= {p.ball: (q, c, line) for line, p in pins.items()}
            for c, pins in gt[q]["refclk"].items(): site |= {p.ball: (q, c, "refclk" + pol) for pol, p in pins.items()}
        quads = set()
        for i in range(self.lanes):
            homes = set()
            for line, s in self.lane_signals(i).items():
                ball = board.ball_of.get(s.port)
                if ball is None: continue
                got = site.get(ball)
                if not got or got[2] != line:
                    out.append(self.error("GT_PIN", f"{s.port} is on {ball} ({self._func(ball)}), which is not a {line.upper()} pin",
                                          s.port, board=board))
                else: homes.add(got[:2])
            if len(homes) > 1:
                out.append(self.error("GT_LANE_SPLIT", f"lane {i} mixes channels {sorted(homes)}; TX and RX share one channel",
                                      *(s.port for s in self.lane_signals(i).values()), board=board))
            quads |= {q for q, _ in homes}
        for port, pol in zip(self.refclk_ports, "pn"):
            ball = board.ball_of.get(port)
            if ball is None: continue
            got = site.get(ball)
            if not got or got[2] != "refclk" + pol:
                out.append(self.error("GT_REFCLK_PIN", f"{port} is on {ball} ({self._func(ball)}), not a MGTREFCLK {pol.upper()} pin", port, board=board))
            elif far := [q for q in quads if abs(q - got[0]) > self.reach]:
                out.append(self.error("GT_REFCLK_REACH", f"the reference clock in quad {got[0]} does not reach quad(s) {far} "
                                      f"(limit here: {self.reach} quad(s) away)", port, board=board))
        return out

    def _func(self, ball):
        p = self.package.by_ball.get(ball)
        return p.func if p else "no such ball"
