"""Quad SPI configuration flash on 7 series: the balls are fixed by the silicon."""
from ..model import Block, PlanError, Signal

BALLS = {"dq[0]": "D00_MOSI", "dq[1]": "D01_DIN", "dq[2]": "_D02_", "dq[3]": "_D03_", "cs_n": "FCS_B"}
STRAPS = {"cclk": "CCLK_0", "pudc_b": "PUDC_B"}      # tied or dedicated: drawn and reserved, not in the XDC


class QspiFlash(Block):
    kind = "qspi"

    def __init__(self, opts, package):
        super().__init__(opts, package)
        if package.family != "7series":
            raise ValueError(f"{self.name}: on UltraScale the flash uses dedicated bank 0 pins, so no block is needed")

    def signals(self):
        kw = dict(block=self.name, dir="inout")
        return ([Signal(f"{self.name}_{n}", role="config", **kw) for n in BALLS]
                + [Signal(f"{self.name}_{n}", role="strap", **kw) for n in STRAPS])

    def _home(self):
        out = {}
        for n, tag in (BALLS | STRAPS).items():
            pin = next((p for p in self.package.pins if tag in p.func), None)
            if not pin: raise PlanError(f"{self.name}: {self.package.name} has no {tag} ball")
            out[f"{self.name}_{n}"] = pin
        return out

    def place(self, board):
        for s in self.signals():
            if s.port not in board.ball_of: board.place(s, self._home()[s.port])

    def check(self, board):
        return [self.error("QSPI_PIN", f"{port} must be on {pin.ball} ({pin.func})", port, board=board)
                for port, pin in self._home().items() if board.ball_of.get(port, pin.ball) != pin.ball]
