"""Quad SPI configuration flash on 7 series: the balls are fixed by the silicon."""
from typing import Any

from ..model import Board, Finding, PlanError, Signal
from ..package import Package, Pin
from .base import Block

BALLS = {"dq[0]": "D00_MOSI", "dq[1]": "D01_DIN", "dq[2]": "_D02_", "dq[3]": "_D03_", "cs_n": "FCS_B"}
STRAPS = {"cclk": "CCLK_0", "pudc_b": "PUDC_B"}      # tied or dedicated: drawn and reserved, not in the XDC


class QspiFlash(Block):
    kind = "qspi"

    def __init__(self, opts: dict[str, Any], package: Package) -> None:
        super().__init__(opts, package)
        if package.family != "7series":
            raise ValueError(f"{self.name}: on UltraScale the flash uses dedicated bank 0 pins, so no block is needed")

    def signals(self) -> list[Signal]:
        flash = [Signal(f"{self.name}_{n}", self.name, "config", "inout") for n in BALLS]
        return flash + [Signal(f"{self.name}_{n}", self.name, "strap", "inout") for n in STRAPS]

    def _home(self) -> dict[str, Pin]:
        """{port: Pin} as the silicon has it."""
        out = {}
        for name, function in (BALLS | STRAPS).items():
            pin = next((p for p in self.package.pins if function in p.func), None)
            if not pin:
                raise PlanError(f"{self.name}: {self.package.name} has no {function} ball")
            out[f"{self.name}_{name}"] = pin
        return out

    def place(self, board: Board) -> None:
        home = self._home()
        for s in board.missing(self.signals()):
            board.place(s, home[s.port])

    def check(self, board: Board) -> list[Finding]:
        return [self.error("QSPI_PIN", f"{port} must be on {pin.ball} ({pin.func})", port, board=board)
                for port, pin in self._home().items() if board.ball_of.get(port, pin.ball) != pin.ball]
