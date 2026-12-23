"""Rules that hold for every design. Interface rules live in each block's check()."""
from collections import Counter, defaultdict
from collections.abc import Callable

from . import iostd
from .model import Board, Design, Finding, Signal
from .package import Pin

AddFinding = Callable[..., None]       # add(level, rule, message, *ports)


def check(design: Design, pinout: dict[str, str]) -> list[Finding]:
    """Findings for {port: ball}. Judges the pinout alone, however it was produced."""
    board = Board.from_pinout(design, pinout)
    out = []

    def add(level: str, rule: str, message: str, *ports: str) -> None:
        out.append(Finding(level, rule, message, ports, tuple(pinout[p] for p in ports if p in pinout)))

    _check_ports(design, pinout, add)
    _check_balls(design, pinout, board, add)
    _check_banks(board, add)
    _check_pairs(board, add)
    _check_clocks(board, add)
    for block in design.blocks:
        out += block.check(board)
    return sorted(out, key=lambda f: (f.level != "error", f.rule, f.message))


def _check_ports(design: Design, pinout: dict[str, str], add: AddFinding) -> None:
    ports = design.signals().keys()
    for port in ports - pinout.keys():
        add("error", "PORT_MISSING", f"{port} has no ball", port)
    for port in pinout.keys() - ports:
        add("error", "PORT_UNKNOWN", f"{port} is not in the spec", port)
    for port, ball in design.locks.items():
        if pinout.get(port, ball) != ball:
            add("error", "LOCK_MOVED", f"{port} is locked to {ball} in the spec", port)


def _check_balls(design: Design, pinout: dict[str, str], board: Board, add: AddFinding) -> None:
    for ball, n in Counter(pinout.values()).items():
        if n > 1:
            add("error", "BALL_TWICE", f"{ball} is used {n} times", *(p for p, b in pinout.items() if b == ball))
    signals = design.signals()
    for port, ball in pinout.items():
        if port in signals and ball not in design.package.by_ball:
            add("error", "BALL_UNKNOWN", f"{port}: {design.package.name} has no ball {ball}", port)
    for s, pin in board.placed():
        if pin.ball in design.avoid:
            add("error", "BALL_AVOIDED", f"{s.port} uses {pin.ball}, which the spec says to avoid", s.port)
        if s.std and not pin.is_io:
            add("error", "NOT_AN_IO", f"{s.port} is on {pin.ball} ({pin.func}), which is not a user I/O", s.port)
        if s.std and pin.is_config:
            add("warning", "CONFIG_PIN", f"{s.port} is on {pin.ball} ({pin.func}), "
                "which configuration may drive or sample", s.port)


def _check_banks(board: Board, add: AddFinding) -> None:
    banks = defaultdict(list)
    for s, pin in board.placed():
        if s.std and pin.is_io:
            banks[pin.io_bank].append((s, pin))
    for bank, uses in banks.items():
        bank_type = board.package.bank_type(bank)
        for s, _ in uses:
            if not iostd.supported(s.std, bank_type, s.dir):
                add("error", "STD_BANK_TYPE", f"{s.port}: {s.std} ({s.dir}) is not available "
                    f"in bank {bank} ({bank_type})", s.port)
        _check_supply(bank, bank_type, board.design.vcco.get(bank), [s for s, _ in uses], add)
        if bank not in board.design.internal_vref:
            _check_vref(bank, uses, add)


def _check_supply(bank: int, bank_type: str, supply: float | None, signals: list[Signal], add: AddFinding) -> None:
    """`supply` is the voltage the board fixes, or None."""
    needs = defaultdict(list)
    for s in signals:
        volts = iostd.required_vcco(s.std, s.dir, s.diff_term)
        if volts is not None:
            needs[volts].append(s.port)
    if supply is None:
        if len(needs) > 1:
            listed = " and ".join(f"{volts} V" for volts in sorted(needs))
            add("error", "VCCO", f"bank {bank} would need {listed} at once",
                *(port for ports in needs.values() for port in ports))
        return
    limit = iostd.MAX_VCCO[bank_type]
    if supply > limit:
        add("error", "VCCO", f"bank {bank} is supplied with {supply} V, but {bank_type} banks take at most {limit} V",
            *(s.port for s in signals))
    for volts, ports in needs.items():
        if volts != supply:
            add("error", "VCCO", f"bank {bank} is supplied with {supply} V but {len(ports)} port(s) need {volts} V",
                *ports)


def _check_vref(bank: int, uses: list[tuple[Signal, Pin]], add: AddFinding) -> None:
    """7 series takes VREF in on ordinary balls; UltraScale has a dedicated one."""
    readers = [s.std for s, _ in uses if iostd.get(s.std).vref and s.dir != "out"]
    taken = [s.port for s, pin in uses if pin.is_vref]
    if readers and taken:
        add("error", "VREF_USED", f"bank {bank} has {readers[0]} inputs, so its VREF balls must stay free "
            "(or list it in internal_vref)", *taken)


def _check_pairs(board: Board, add: AddFinding) -> None:
    for s, pin in board.placed():
        if not s.pol or not (pin.is_io or pin.is_gt):
            continue
        if pin.is_io and pin.pol != s.pol:
            add("error", "DIFF_POLARITY", f"{s.port} is on {pin.ball} ({pin.func}), not a {s.pol} ball", s.port)
        mate = board.pin(s.mate)
        if s.pol == "P" and mate and mate != board.package.partner(pin):
            add("error", "DIFF_PAIR", f"{s.port}/{s.mate} are on {pin.ball}/{mate.ball}, which are not a P/N pair",
                s.port, s.mate)


def _check_clocks(board: Board, add: AddFinding) -> None:
    for s, pin in board.placed():
        if not s.clock or not pin.is_io:
            continue
        if not pin.clock_capable:
            add("error", "CLOCK_PIN", f"{s.port} is on {pin.ball} ({pin.func}), which is not clock-capable", s.port)
        elif not s.pol and pin.pol != "P":
            add("error", "CLOCK_N_SIDE", f"{s.port} is single-ended, so it must use the P ball of a "
                f"clock-capable pair, not {pin.ball}", s.port)
