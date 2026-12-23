"""Interface types. Register a new one here and it works in specs, plans, checks and drawings."""
from ..model import Block
from .dram import Dram
from .gpio import Gpio
from .gt import Transceivers
from .ioserdes import IoSerdes
from .qspi import QspiFlash

KINDS: dict[str, type[Block]] = {cls.kind: cls for cls in (Dram, Transceivers, IoSerdes, Gpio, QspiFlash)}
# Placement order: least freedom first.
PLACE_ORDER = ["qspi", "gt", "dram", "ioserdes", "gpio"]
