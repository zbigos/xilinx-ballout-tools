"""Source-synchronous parallel links on ordinary I/O: LVDS lanes through ISERDES / OSERDES."""
from ..model import REQUIRED, Block, PlanError, Signal, diff, free_pairs, pairs_of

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

    def __init__(self, opts, package):
        super().__init__(opts, package)
        o = self.opt
        if o["dir"] not in ("rx", "tx"): raise ValueError(f"{self.name}: dir must be rx or tx")
        if o["clocking"] not in ("bufio", "mmcm"): raise ValueError(f"{self.name}: clocking must be bufio or mmcm")
        if o["rate"] not in ("ddr", "sdr"): raise ValueError(f"{self.name}: rate must be ddr or sdr")
        legal = FACTORS[(package.family == "7series", o["rate"])]
        if o["factor"] not in legal:
            raise ValueError(f"{self.name}: factor {o['factor']} is not possible in {o['rate'].upper()}; use one of {legal}")
        self.rx = o["dir"] == "rx"
        self.caption = f"ISERDES 1:{o['factor']}" if self.rx else f"OSERDES {o['factor']}:1"
        self.wide = o["factor"] > 8       # cascaded: also uses the SERDES behind the partner ball

    def signals(self):
        o = self.opt
        kw = dict(block=self.name, dir="in" if self.rx else "out", std=o["std"], group=self.name,
                  diff_term=bool(self.rx and o["diff_term"]))
        clk = dict(role="clock", clock=self.rx)
        if o["diff"]:
            out = diff(f"{self.name}_clk", **kw, **clk) if o["clock"] else []
            return out + [s for i in range(o["lanes"]) for s in diff(f"{self.name}[{i}]", role="data", **kw)]
        out = [Signal(f"{self.name}_clk", **kw, **clk)] if o["clock"] else []
        return out + [Signal(f"{self.name}[{i}]", role="data", needs_partner=self.wide, **kw) for i in range(o["lanes"])]

    # --------------------------------------------------------------- planning
    def place(self, board):
        todo = [s for s in self.signals() if s.port not in board.ball_of]
        if not todo: return
        locked = {board.pin(s.port).bank for s in self.signals() if board.pin(s.port)}
        banks = [self.opt["bank"]] if self.opt["bank"] else sorted(locked) or list(self.package.io_banks)
        plans = [pl for b in banks if (pl := self._fit(board, b, todo))]
        if not plans:
            raise PlanError(f"{self.name}: no bank ({', '.join(map(str, banks))}) has {len(todo)} free "
                            f"{self.opt['std']} balls" + (" including a clock-capable pair" if self.rx and self.opt["clock"] else "")
                            + "; free a bank, relax VCCO, or split the link into two blocks")
        for s, p in min(plans, key=lambda pl: sum(self.cost(p) for _, p in pl)): board.place(s, p)

    def _fit(self, board, bank, todo):
        """[(signal, pin)] for this bank, or None. The clock picks first, lanes then run along the edge."""
        if bank not in self.package.io_banks: raise PlanError(f"{self.name}: no I/O bank {bank} on {self.package.name}")
        if self.package.bank_type(bank) == "HD" or not board.accepts(bank, todo[0]): return None
        pairs, singles = pairs_of(todo)
        # Every site is a tuple of balls; `items` are the signals that fill it.
        items = pairs or [(s,) for s in singles]
        if pairs: sites = free_pairs(board, bank, todo)
        elif self.wide: sites = [(p,) for p, _ in free_pairs(board, bank, todo)]
        else: sites = [(p,) for p in self.package.io_banks[bank] if board.usable(p) and p.lane is not None]
        sites.sort(key=lambda site: self.cost(site[0]))
        out = []
        for item in [i for i in items if i[0].role == "clock"]:
            site = next((s for s in sites if not self.rx or (s[0].clock_capable and s[0].pol == "P")), None)
            if not site: return None
            sites.remove(site); out += zip(item, site)
        data = [i for i in items if i[0].role != "clock"]
        if self.rx: sites.sort(key=lambda s: (s[0].clock_capable is not None, self.cost(s[0])))   # spare the clock pins
        if len(sites) < len(data): return None
        chosen = sites[:len(data)]
        edge = self.opt["edge"] or self.package.side([s[0] for s in chosen] or [out[0][1]])
        chosen.sort(key=lambda s: (s[0].along(edge), s[0].depth(edge, self.package)))
        return out + [sp for item, site in zip(data, chosen) for sp in zip(item, site)]

    # --------------------------------------------------------------- checking
    def check(self, board):
        out = []
        placed = [(s, p) for s in self.signals() if (p := board.pin(s.port)) and p.is_io]
        if hd := [s.port for s, p in placed if p.io_type == "HD"]:
            out.append(self.error("IOSERDES_HD_BANK", "HD banks have no ISERDES/OSERDES", *hd, board=board))
        banks = {p.bank for _, p in placed}
        clock = next((p for s, p in placed if s.role == "clock"), None)
        if self.rx and clock:
            away = [(s, p) for s, p in placed if p.bank != clock.bank]
            if away and self.opt["clocking"] == "bufio":
                out.append(self.error("IOSERDES_CLOCK_BANK", f"the clock is in bank {clock.bank} but data is also in "
                                      f"{sorted(banks - {clock.bank})}; a regional I/O clock only reaches its own bank "
                                      "(move the lanes, or set clocking: mmcm)", *(s.port for s, _ in away), board=board))
            elif far := [p.bank for _, p in away if self.package.column(p.bank) != self.package.column(clock.bank)
                         or abs(p.bank - clock.bank) > 1]:
                out.append(self.warning("IOSERDES_CLOCK_FAR", f"data in bank(s) {sorted(set(far))} is far from the clock in bank {clock.bank}"))
        elif len(banks) > 1:
            out.append(self.warning("IOSERDES_SPREAD", f"lanes are spread over banks {sorted(banks)}; expect more lane-to-lane skew"))
        if self.wide and not self.opt["diff"]:
            for s, p in placed:
                mate = self.package.partner(p)
                if s.role == "data" and (not mate or mate.ball in board.signal_at):
                    out.append(self.error("IOSERDES_WIDTH", f"{s.port} at 1:{self.opt['factor']} needs the SERDES behind "
                                          f"{mate.ball if mate else 'a partner ball'}, so that ball must stay unused", s.port, board=board))
        return out
