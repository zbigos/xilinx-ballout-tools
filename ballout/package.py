"""Read AMD package pinout files (`<part>pkg.txt`) into Pin objects."""
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

BALL = re.compile(r"([A-Z]{1,2})(\d{1,2})")
# Dual-purpose configuration functions. XADC names (AD4P) deliberately do not match.
CONFIG_FUNC = re.compile(
    r"_(D\d\d|A\d\d|FCS_B|FCS2_B|PUDC_B|EMCCLK|CSI|RDWR|DOUT|CSO|ADV_B|FOE_B|FWE|RS\d|I2C|SMBALERT|PERSTN\d)(_|$)")
EDGES = ("left", "right", "top", "bottom")


@dataclass(frozen=True)
class Pin:
    ball: str
    func: str
    bank: int | None
    io_type: str          # HR, HP, HD, GTP, GTX, GTH, GTY, CONFIG, NA
    col: int              # 1 = leftmost, top view
    row: int              # 1 = row A = topmost, top view
    lane: int | None      # byte lane T0..T3
    lane_pos: int | None  # N0..N12 inside the lane (UltraScale only)
    pair: int | None      # the 7 in IO_L7P
    pol: str | None       # P / N

    @property
    def is_io(self):
        return self.func.startswith("IO_") and self.io_type in ("HR", "HP", "HD")

    @property
    def is_gt(self):
        return bool(re.match(r"MGT(REFCLK|[PXHYZ][TR]X)", self.func))

    @property
    def is_vref(self):
        return self.is_io and "VREF" in self.func

    @property
    def is_vr(self):
        return self.is_io and re.search(r"_VR[NP]", self.func) is not None

    @property
    def is_dqs(self):
        return "_DQS" in self.func

    @property
    def is_config(self):
        return self.is_io and CONFIG_FUNC.search(self.func) is not None

    @property
    def clock_capable(self):
        """MRCC / SRCC (7 series), GC / HDGC (UltraScale), else None."""
        m = re.search(r"_(MRCC|SRCC|HDGC|GC)(_|$)", self.func)
        return m.group(1) if m else None

    def depth(self, edge, package):
        """Ball rows between this ball and a package edge; 1 = outermost."""
        return {"left": self.col, "right": package.cols + 1 - self.col,
                "top": self.row, "bottom": package.rows + 1 - self.row}[edge]

    def along(self, edge):
        return self.row if edge in ("left", "right") else self.col


def row_labels(labels):
    return sorted(labels, key=lambda s: (len(s), s))


class Package:
    def __init__(self, name, records):
        self.name = name.lower()
        self.row_names = row_labels({BALL.fullmatch(r[0]).group(1) for r in records})
        self.pins = [self._pin(*r) for r in records]
        self.by_ball = {p.ball: p for p in self.pins}
        self.rows = len(self.row_names)
        self.cols = max(p.col for p in self.pins)

    def _pin(self, ball, func, bank, io_type):
        letters, col = BALL.fullmatch(ball).groups()
        lane = re.search(r"_T([0-3])([LU])?(_|$)", func)
        lane_pos = re.search(r"_N(\d+)(_|$)", func) if lane and lane[2] else None      # T1L, T1U: UltraScale
        pair = re.match(r"IO_L(\d+)([PN])_", func)
        return Pin(
            ball, func, bank, io_type,
            col=int(col),
            row=self.row_names.index(letters) + 1,
            lane=int(lane[1]) if lane else None,
            lane_pos=int(lane_pos[1]) if lane_pos else None,
            pair=int(pair[1]) if pair else None,
            pol=pair[2] if pair else None,
        )

    @classmethod
    def load(cls, path):
        # Some of AMD's files have no Device/Package line, so start from the file name: xczu7evfbvb900pkg.txt
        name = Path(path).stem.removesuffix("pkg")
        columns, records = None, []
        for line in Path(path).read_text().splitlines():
            t = line.split()
            if line.startswith("Device/Package"):
                name = t[1]
            elif t[:3] == ["Pin", "Pin", "Name"]:
                # column titles contain spaces, so split them on runs of 2+ blanks
                columns = re.split(r"\s{2,}", line.strip())
            elif columns and len(t) == len(columns) and BALL.fullmatch(t[0]):
                r = dict(zip(columns, t))
                bank = int(r["Bank"]) if r["Bank"].isdigit() else None
                records.append((r["Pin"], r["Pin Name"], bank, r["I/O Type"]))
        if not records:
            raise ValueError(f"{path} is not an AMD package pinout file (<part>pkg.txt)")
        return cls(name, records)

    @property
    def family(self):
        """The grade letter is C (commercial), A (automotive) or Q (defence)."""
        if re.match(r"x[caq]7", self.name):
            return "7series"
        if re.match(r"x[caq](zu|[kva]u\d+p)", self.name):
            return "ultrascale+"
        return "ultrascale"

    @cached_property
    def io_banks(self):
        banks = defaultdict(list)
        for p in self.pins:
            if p.is_io:
                banks[p.bank].append(p)
        return dict(sorted(banks.items()))

    @cached_property
    def _partners(self):
        """{ball: Pin} for I/O pairs (IO_L7P / IO_L7N) and transceiver pairs (MGTPTXP0 / MGTPTXN0)."""
        halves = defaultdict(list)
        for p in self.pins:
            if p.is_io and p.pair:
                halves[p.bank, p.pair].append(p)
            elif p.is_gt:
                halves[p.bank, re.sub(r"[PN](\d?_)", r"\1", p.func)].append(p)
        out = {}
        for pins in halves.values():
            if len(pins) == 2:
                a, b = pins
                out |= {a.ball: b, b.ball: a}
        return out

    def partner(self, pin):
        """The other half of a differential pair, or None (IO_0, IO_25, N12...)."""
        return self._partners.get(pin.ball)

    def ball_name(self, text, where):
        """The ball as this package spells it. `where` starts the error message."""
        ball = str(text).upper()
        if ball not in self.by_ball:
            raise ValueError(f"{where}: {self.name} has no ball {text}")
        return ball

    def lane(self, bank, lane):
        return [p for p in self.io_banks.get(bank, []) if p.lane == lane]

    def bank_type(self, bank):
        return self.io_banks[bank][0].io_type

    def column(self, bank):
        """I/O column id. 7 series: the decade (banks 1x / 3x). UltraScale: a run of consecutive bank numbers."""
        if self.family == "7series":
            return bank // 10
        while bank - 1 in self.io_banks:
            bank -= 1
        return bank

    @cached_property
    def gt(self):
        """{quad: {"channels": {n: {"txp": Pin, ...}}, "refclk": {n: {"p": Pin, "n": Pin}}}}"""
        quads = {}
        for p in self.pins:
            if not p.is_gt:
                continue
            q = quads.setdefault(p.bank, dict(channels={}, refclk={}))
            if m := re.match(r"MGT[PXHYZ]([TR]X)([PN])(\d)_", p.func):
                q["channels"].setdefault(int(m[3]), {})[(m[1] + m[2]).lower()] = p
            elif m := re.match(r"MGTREFCLK(\d)([PN])_", p.func):
                q["refclk"].setdefault(int(m[1]), {})[m[2].lower()] = p
        return dict(sorted(quads.items()))

    def side(self, pins):
        """Package edge that a set of balls is closest to on average."""
        return min(EDGES, key=lambda e: sum(p.depth(e, self) for p in pins))
