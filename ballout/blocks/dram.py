"""DDR3/DDR3L on 7 series (MIG, UG586) and DDR4 on UltraScale/UltraScale+ (PG150)."""
import re
from itertools import combinations

from ..model import REQUIRED, Block, PlanError, Signal, pairs_of

TYPES = {           # data standard, address standard, families
    "ddr3": ("SSTL15", "SSTL15", ("7series",)),
    "ddr3l": ("SSTL135", "SSTL135", ("7series",)),
    "ddr4": ("POD12", "SSTL12", ("ultrascale", "ultrascale+")),
}
# UltraScale byte lane positions (PG150)
N_DM, N_DQS, N_DQ, N_SHARED = 0, (6, 7), (2, 3, 4, 5, 8, 9, 10, 11), (1, 12)


def parse_lane(text):
    m = re.fullmatch(r"(\d+)[./ ]?T([0-3])", str(text))
    if not m: raise ValueError(f"byte lane {text!r}: write it as BANK.T#, e.g. 35.T0")
    return int(m[1]), int(m[2])


def lane_name(lane): return f"{lane[0]}.T{lane[1]}"


def mean(values):
    values = list(values)
    return sum(values) / len(values)


class Dram(Block):
    kind = "dram"
    options = {
        "type": REQUIRED, "width": REQUIRED,     # data bits, multiple of 8
        "addr_bits": None,                       # ddr3: A0..; default 16. ddr4: 17 (A14-A16 = WE/CAS/RAS)
        "bg_bits": 1,                            # ddr4: 1 for x16 chips, 2 for x4/x8
        "dm": True, "sys_clk": False,            # sys_clk: also place the controller's differential clock
        "banks": None, "addr_bank": None,        # restrict or fix the choice
        "addr_lanes": None, "byte_lanes": None,  # e.g. [0, 1, 2] and ["35.T3", "35.T0"] (byte 0 first)
        "addr_near": None,                       # [col, row] the address balls gather around
        "dci_cascade": False, "prefix": None,
    }

    def __init__(self, opts, package):
        super().__init__(opts, package)
        o = self.opt
        if o["type"] not in TYPES: raise ValueError(f"{self.name}: type must be one of {sorted(TYPES)}")
        self.data_std, self.addr_std, families = TYPES[o["type"]]
        if package.family not in families:
            raise ValueError(f"{self.name}: {o['type']} is supported on {'/'.join(families)}, not {package.family}")
        if o["width"] % 8 or not 8 <= o["width"] <= 80:
            raise ValueError(f"{self.name}: width must be a multiple of 8, up to 80")
        self.nbytes, self.ddr4 = o["width"] // 8, o["type"] == "ddr4"
        self.prefix = o["prefix"] if o["prefix"] is not None else f"{self.name}_"
        if o["byte_lanes"] and len(o["byte_lanes"]) != self.nbytes:
            raise ValueError(f"{self.name}: byte_lanes needs {self.nbytes} entries")
        if o["addr_near"] and len(o["addr_near"]) != 2:
            raise ValueError(f"{self.name}: addr_near must be [column, row]")

    # ---------------------------------------------------------------- signals
    def _ends(self): return ("dqs_t", "dqs_c", "ck_t", "ck_c") if self.ddr4 else ("dqs_p", "dqs_n", "ck_p", "ck_n")

    def byte_signals(self, k):
        pre, (dp, dn, *_) = self.prefix, self._ends()
        kw = dict(block=self.name, dir="inout", group=f"{self.name} byte {k}")
        a, b = f"{pre}{dp}[{k}]", f"{pre}{dn}[{k}]"
        out = [Signal(a, role="dqs", std="DIFF_" + self.data_std, pol="P", mate=b, **kw),
               Signal(b, role="dqs", std="DIFF_" + self.data_std, pol="N", mate=a, **kw)]
        out += [Signal(f"{pre}dq[{8 * k + i}]", role="dq", std=self.data_std, **kw) for i in range(8)]
        if self.opt["dm"]:
            name = "dm_dbi_n" if self.ddr4 else "dm"
            out.append(Signal(f"{pre}{name}[{k}]", role="dm", std=self.data_std,
                              **(kw if self.ddr4 else kw | dict(dir="out"))))
        return out

    def addr_signals(self):
        pre, (*_, cp, cn) = self.prefix, self._ends()
        kw = dict(block=self.name, dir="out", group=f"{self.name} addr/cmd")
        a, b = f"{pre}{cp}[0]", f"{pre}{cn}[0]"
        ck = [Signal(a, role="ck", std="DIFF_" + self.addr_std, pol="P", mate=b, **kw),
              Signal(b, role="ck", std="DIFF_" + self.addr_std, pol="N", mate=a, **kw)]
        if self.ddr4:
            names = ([f"adr[{i}]" for i in range(self.opt["addr_bits"] or 17)] + ["ba[0]", "ba[1]"]
                     + [f"bg[{i}]" for i in range(self.opt["bg_bits"])]
                     + ["act_n", "cs_n[0]", "odt[0]", "cke[0]", "reset_n"])
        else:
            names = ([f"addr[{i}]" for i in range(self.opt["addr_bits"] or 16)] + [f"ba[{i}]" for i in range(3)]
                     + ["ras_n", "cas_n", "we_n", "cs_n[0]", "odt[0]", "cke[0]", "reset_n"])
        return ck + [Signal(pre + n, role="addr", std=self.addr_std, **kw) for n in names]

    def clock_signals(self):
        if not self.opt["sys_clk"]: return []
        a, b = f"{self.name}_sys_clk_p", f"{self.name}_sys_clk_n"
        kw = dict(block=self.name, role="sysclk", dir="in", std="DIFF_" + self.addr_std, clock=True,
                  group=f"{self.name} sys_clk in")
        return [Signal(a, pol="P", mate=b, **kw), Signal(b, pol="N", mate=a, **kw)]

    def signals(self):
        return [s for k in range(self.nbytes) for s in self.byte_signals(k)] + self.addr_signals() + self.clock_signals()

    # --------------------------------------------------------------- planning
    def _room(self, board, lane, signals):
        """Balls of a lane that these signals may use: free ones plus any they already hold (locks)."""
        mine = {board.ball_of[s.port] for s in signals if s.port in board.ball_of}
        return [p for p in self.package.lane(*lane) if p.ball in mine or board.usable(p)]

    def _fits_byte(self, board, lane, k):
        sig = self.byte_signals(k)
        pins = self._room(board, lane, sig)
        if self.ddr4:
            need = {*N_DQS, *N_DQ} | ({N_DM} if self.opt["dm"] else set())
            return need <= {p.lane_pos for p in pins}
        return sum(p.is_dqs for p in pins) == 2 and len(pins) >= len(sig)

    def _addr_pins(self, board, bank, lanes):
        return [p for t in lanes for p in self._room(board, (bank, t), self.addr_signals())]

    def _bank_sets(self, board):
        """Candidate groups of adjacent banks in one I/O column."""
        ok = [b for b in self.package.io_banks
              if board.accepts(b, self.addr_signals()[2]) and (not self.ddr4 or self.package.bank_type(b) == "HP")]
        if self.opt["banks"]:
            if bad := [b for b in self.opt["banks"] if b not in ok]:
                raise PlanError(f"{self.name}: bank(s) {bad} cannot run {self.addr_std} "
                                "(missing on this package, wrong bank type, or another VCCO)")
            return [sorted(self.opt["banks"])]
        runs = [ok[i:i + n] for n in (1, 2, 3) for i in range(len(ok) - n + 1)]
        return [r for r in runs if r[-1] - r[0] == len(r) - 1 and len({self.package.column(b) for b in r}) == 1]

    def _locked_lanes(self, board):
        """{byte: lane} dictated by locked balls."""
        out = {}
        for k in range(self.nbytes):
            for s in self.byte_signals(k):
                if pin := board.pin(s.port): out[k] = (pin.bank, pin.lane)
        return out

    def _choose_lanes(self, board):
        """(byte lanes in byte order, address bank, address lanes) with the lowest total ball cost."""
        o, n_addr = self.opt, len(self.addr_signals())
        fixed = {k: parse_lane(t) for k, t in enumerate(o["byte_lanes"] or [])} | self._locked_lanes(board)
        locked_addr = {(p.bank, p.lane) for s in self.addr_signals() if (p := board.pin(s.port))}
        lane_cost = lambda lane: mean(self.cost(p) for p in self.package.lane(*lane))
        best = None
        for banks in self._bank_sets(board):
            if not {b for b, _ in fixed.values()} <= set(banks): continue
            candidates = [o["addr_bank"]] if o["addr_bank"] else [banks[1]] if len(banks) == 3 else banks
            for ab in candidates:
                if ab not in banks or not {b for b, _ in locked_addr} <= {ab}: continue
                groups = [tuple(o["addr_lanes"])] if o["addr_lanes"] else \
                    [tuple(range(i, i + n)) for n in (2, 3, 4) for i in range(5 - n)]
                for lanes in groups:
                    addr = self._addr_pins(board, ab, lanes)
                    if len(addr) < n_addr: continue
                    taken = {(ab, t) for t in lanes} | locked_addr
                    if taken & set(fixed.values()): continue
                    todo = [k for k in range(self.nbytes) if k not in fixed]
                    free = [(b, t) for b in banks for t in range(4)
                            if (b, t) not in taken and (b, t) not in fixed.values()
                            and self._fits_byte(board, (b, t), todo[0] if todo else 0)]
                    if len(free) < len(todo): continue
                    pick = sorted(free, key=lane_cost)[:len(todo)]
                    total = (11 * sum(map(lane_cost, [*pick, *fixed.values()]))
                             + n_addr * mean(self.cost(p) for p in addr))
                    if best is None or total < best[0]: best = (total, pick, todo, fixed, ab, lanes)
        if best is None:
            raise PlanError(f"{self.name}: no set of adjacent banks has room for {self.nbytes} byte lane(s) plus "
                            f"{n_addr} address/control balls in one bank"
                            + (" (try other banks, or fewer fixed lanes)" if o["banks"] or fixed else ""))
        _, pick, todo, fixed, ab, lanes = best
        # Bytes run along the edge, starting at the address end (the fly-by order).
        edge = self._edge(pick + list(fixed.values()))
        where = lambda lane: mean(p.along(edge) for p in self.package.lane(*lane))
        pick.sort(key=where)
        start = mean(p.along(edge) for t in lanes for p in self.package.lane(ab, t))
        if pick and abs(where(pick[-1]) - start) < abs(where(pick[0]) - start): pick.reverse()
        chosen = fixed | dict(zip(todo, pick))
        return [chosen[k] for k in range(self.nbytes)], ab, lanes

    def _edge(self, lanes):
        return self.opt["edge"] or self.package.side([p for l in lanes for p in self.package.lane(*l)])

    def place(self, board):
        lanes, addr_bank, addr_lanes = self._choose_lanes(board)
        edge = self._edge(lanes)
        along = lambda ps: mean(p.along(edge) for p in ps)
        addr = self._addr_pins(board, addr_bank, addr_lanes)
        data = [p for l in lanes for p in self.package.lane(*l)]
        toward = 1 if along(addr) <= along(data) else -1    # direction of the fly-by along the edge
        for k, lane in enumerate(lanes): self._place_byte(board, k, lane, edge, toward)
        self._place_clock(board, addr_bank, addr_lanes)
        self._place_addr(board, addr_bank, addr_lanes, edge, toward)

    def _place_byte(self, board, k, lane, edge, toward):
        if not self._fits_byte(board, lane, k):
            raise PlanError(f"{self.name}: byte {k} does not fit in lane {lane_name(lane)}")
        todo = [s for s in self.byte_signals(k) if s.port not in board.ball_of]
        role = lambda r: [s for s in todo if s.role == r]
        pins = [p for p in self.package.lane(*lane) if board.usable(p)]
        if self.ddr4:
            strobe = {"P": N_DQS[0], "N": N_DQS[1]}
            at = {p.lane_pos: p for p in pins}
            for s in role("dqs"): board.place(s, at[strobe[s.pol]])
            for s in role("dm"): board.place(s, at[N_DM])
            pins = [p for p in pins if p.lane_pos in N_DQ]
        else:
            for s in role("dqs"): board.place(s, next(p for p in pins if p.is_dqs and p.pol == s.pol))
            pins = sorted([p for p in pins if not p.is_dqs], key=lambda p: p.depth(edge, self.package))
            for s in role("dm"): board.place(s, pins.pop())      # DM is the least critical: deepest ball
        # DQ bits follow the edge. Any order inside the byte is legal, so layout can swap them later.
        pins = sorted(pins[:len(role("dq"))], key=lambda p: toward * p.along(edge))
        for s, p in zip(role("dq"), pins): board.place(s, p)

    def _place_clock(self, board, addr_bank, addr_lanes):
        """System clock on a clock-capable pair in the interface's column, address bank preferred."""
        todo = [s for s in self.clock_signals() if s.port not in board.ball_of]
        if not todo: return
        col = self.package.column(addr_bank)
        pairs = [(p, self.package.partner(p)) for b in self.package.io_banks for p in self.package.io_banks[b]
                 if p.pol == "P" and p.clock_capable and self.package.column(b) == col and board.accepts(b, todo[0])]
        pairs = [(p, n) for p, n in pairs if board.usable(p) and board.usable(n)]
        # only sit among the address lanes if the address bus still fits afterwards
        if len(self._addr_pins(board, addr_bank, addr_lanes)) < len(self.addr_signals()) + 2:
            pairs = [(p, n) for p, n in pairs if p.bank != addr_bank or p.lane not in addr_lanes]
        if not pairs: raise PlanError(f"{self.name}: no free clock-capable pair for sys_clk in the column of bank {addr_bank}")
        # deepest pair first: it is slow, so leave the easy escapes to the address bus
        p, n = min(pairs, key=lambda pn: (abs(pn[0].bank - addr_bank), -self.cost(pn[0])))
        for s in todo: board.place(s, p if s.pol == "P" else n)

    def _place_addr(self, board, bank, lanes, edge, toward):
        pool = [p for t in lanes for p in self.package.lane(bank, t) if board.usable(p)]
        if self.opt["addr_near"]:
            x, y = self.opt["addr_near"]
        else:                                                    # where the address block meets the data
            a = [p.along(edge) for p in pool]
            end = max(a) if toward > 0 else min(a)
            x, y = {"left": (0, end), "right": (self.package.cols + 1, end),
                    "top": (end, 0), "bottom": (end, self.package.rows + 1)}[edge]
        near = lambda p: ((p.col - x) ** 2 + (p.row - y) ** 2) ** 0.5
        pool.sort(key=near)
        todo = [s for s in self.addr_signals() if s.port not in board.ball_of]
        for ps, ns in pairs_of(todo)[0]:
            p = next((p for p in pool if p.pol == "P" and not p.is_dqs and self.package.partner(p) in pool), None)
            if not p: raise PlanError(f"{self.name}: no free P/N pair for CK in bank {bank}")
            for s, pin in ((ps, p), (ns, self.package.partner(p))):
                board.place(s, pin); pool.remove(pin)
        rest = [s for s in todo if s.port not in board.ball_of]
        if len(rest) > len(pool):
            raise PlanError(f"{self.name}: {len(rest)} address signals for {len(pool)} balls in bank {bank} lanes {lanes}")
        for s, p in zip(rest, pool): board.place(s, p)

    # --------------------------------------------------------------- checking
    def check(self, board):
        out, data_lanes = [], {}
        err = lambda rule, msg, *ports: out.append(self.error(rule, msg, *ports, board=board))
        for k in range(self.nbytes):
            sig = [(s, board.pin(s.port)) for s in self.byte_signals(k)]
            sig = [(s, p) for s, p in sig if p and p.is_io]
            if not sig: continue
            home = {(p.bank, p.lane) for _, p in sig}
            if len(home) > 1:
                err("DRAM_BYTE_SPLIT", f"byte {k} is spread over {', '.join(lane_name(l) for l in sorted(home, key=str))}; "
                    "DQ, DQS and DM of a byte must share one byte lane", *(s.port for s, _ in sig))
            for lane in home:
                if data_lanes.setdefault(lane, k) != k:
                    err("DRAM_LANE_SHARED", f"bytes {data_lanes[lane]} and {k} both use lane {lane_name(lane)}")
            for s, p in sig: self._check_byte_pin(s, p, err)
        ports = [(s, board.pin(s.port)) for s in self.addr_signals()]
        ports = [(s, p) for s, p in ports if p and p.is_io]
        core = [(s, p) for s, p in ports if not s.port.endswith("reset_n")]     # reset_n is slow and static
        addr_banks = {p.bank for _, p in core}
        if len(addr_banks) > 1:
            err("DRAM_ADDR_SPLIT", f"address/control is spread over banks {sorted(addr_banks)}; it must stay in one bank",
                *(s.port for s, _ in core))
        for s, p in ports:
            if (p.bank, p.lane) in data_lanes and not (self.ddr4 and p.lane_pos in N_SHARED):
                err("DRAM_ADDR_IN_DATA_LANE", f"{s.port} on {p.ball} sits in lane {lane_name((p.bank, p.lane))}, "
                    f"which carries byte {data_lanes[(p.bank, p.lane)]}", s.port)
            elif p.lane is None:
                err("DRAM_ADDR_NO_LANE", f"{s.port} on {p.ball} ({p.func}) is not in a byte lane", s.port)
        self._check_banks({b for b, _ in data_lanes} | addr_banks, addr_banks, board, err)
        return out

    def _check_byte_pin(self, s, p, err):
        if not self.ddr4:
            if s.role == "dqs" and not p.is_dqs:
                err("DRAM_DQS_PIN", f"{s.port} is on {p.ball} ({p.func}); it must use the lane's DQS pair", s.port)
            return
        allowed = {"dqs": N_DQS, "dm": (N_DM,), "dq": N_DQ}[s.role]
        if p.lane_pos not in allowed:
            err("DRAM_LANE_POSITION", f"{s.port} is on N{p.lane_pos} ({p.ball}); {s.role} must use "
                + "/".join(f"N{n}" for n in allowed), s.port)

    def _check_banks(self, banks, addr_banks, board, err):
        pk = self.package
        if not banks: return
        lo, hi = min(banks), max(banks)
        if len({pk.column(b) for b in banks}) > 1 or hi - lo != len(banks) - 1:
            err("DRAM_BANKS_NOT_ADJACENT", f"banks {sorted(banks)} must be adjacent and in one I/O column")
        if len(banks) > 3: err("DRAM_TOO_MANY_BANKS", f"{len(banks)} banks used; an interface spans at most 3")
        if len(banks) == 3 and addr_banks and addr_banks != {lo + 1}:
            err("DRAM_ADDR_NOT_MIDDLE", f"address/control is in bank {sorted(addr_banks)}; with three banks it must be the middle one ({lo + 1})")
        if self.ddr4 and (bad := [b for b in banks if pk.bank_type(b) != "HP"]):
            err("DRAM_BANK_TYPE", f"DDR4 needs HP banks; {sorted(bad)} are not")
        for b in banks:
            vr = [p for p in pk.io_banks[b] if p.is_vr and p.ball in board.signal_at]
            if vr and not self.opt["dci_cascade"]:
                err("DRAM_VRP_USED", f"{', '.join(p.ball for p in vr)} in bank {b} is needed for the DCI reference resistor "
                    "(or set dci_cascade: true)", *(board.signal_at[p.ball].port for p in vr))
        for s in self.clock_signals():
            p = board.pin(s.port)
            if p and p.is_io and pk.column(p.bank) != pk.column(lo):
                err("DRAM_SYSCLK_COLUMN", f"{s.port} is in bank {p.bank}, outside the interface's I/O column", s.port)
