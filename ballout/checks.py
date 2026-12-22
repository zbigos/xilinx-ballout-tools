"""Rules that hold for every design. Interface rules live in each block's check()."""
from collections import Counter, defaultdict

from . import iostd
from .model import Board, Finding


def check(design, pinout):
    """Findings for {port: ball}. Judges the pinout alone, however it was produced."""
    signals, by_ball = design.signals(), design.package.by_ball
    out = []
    add = lambda level, rule, msg, ports=(): out.append(
        Finding(level, rule, msg, tuple(ports), tuple(pinout[p] for p in ports if p in pinout)))
    for port in signals.keys() - pinout.keys(): add("error", "PORT_MISSING", f"{port} has no ball", [port])
    for port in pinout.keys() - signals.keys(): add("error", "PORT_UNKNOWN", f"{port} is not in the spec", [port])
    for ball, n in Counter(pinout.values()).items():
        if n > 1: add("error", "BALL_TWICE", f"{ball} is used {n} times", [p for p, b in pinout.items() if b == ball])
    for port, ball in design.locks.items():
        if pinout.get(port, ball) != ball: add("error", "LOCK_MOVED", f"{port} is locked to {ball} in the spec", [port])

    board = Board(design)
    for port, ball in pinout.items():
        if port not in signals: continue
        if ball not in by_ball: add("error", "BALL_UNKNOWN", f"{port}: {design.package.name} has no ball {ball}", [port])
        elif ball not in board.signal_at: board.place(signals[port], by_ball[ball])

    banks = defaultdict(list)
    for port, ball in board.ball_of.items():
        s, p = signals[port], by_ball[ball]
        if ball in design.avoid: add("error", "BALL_AVOIDED", f"{port} uses {ball}, which the spec says to avoid", [port])
        if s.std:
            if not p.is_io: add("error", "NOT_AN_IO", f"{port} is on {ball} ({p.func}), which is not a user I/O", [port])
            else: banks[p.bank].append((s, p))
    for bank, uses in banks.items(): _check_bank(design, bank, uses, add)
    _check_pairs(board, add)
    _check_clocks(banks, add)
    for block in design.blocks: out += block.check(board)
    return sorted(out, key=lambda f: (f.level != "error", f.rule, f.message))


def _check_bank(design, bank, uses, add):
    kind = design.package.bank_type(bank)
    needs = defaultdict(list)
    for s, p in uses:
        if not iostd.supported(s.std, kind, s.dir):
            add("error", "STD_BANK_TYPE", f"{s.port}: {s.std} ({s.dir}) is not available in bank {bank} ({kind})", [s.port])
        volts = iostd.required_vcco(s.std, s.dir, s.diff_term)
        if volts is not None: needs[volts].append(s.port)
        if p.is_config:
            add("warning", "CONFIG_PIN", f"{s.port} is on {p.ball} ({p.func}), which configuration may drive or sample", [s.port])
    board_v = design.vcco.get(bank)
    if board_v is not None and board_v > iostd.MAX_VCCO[kind]:
        add("error", "VCCO", f"bank {bank} is supplied with {board_v} V, but {kind} banks take at most {iostd.MAX_VCCO[kind]} V",
            [s.port for s, _ in uses])
    for volts, ports in needs.items():
        if board_v is not None and volts != board_v:
            add("error", "VCCO", f"bank {bank} is supplied with {board_v} V but {len(ports)} port(s) need {volts} V", ports)
    if board_v is None and len(needs) > 1:
        add("error", "VCCO", f"bank {bank} would need {' and '.join(f'{v} V' for v in sorted(needs))} at once",
            [p for ports in needs.values() for p in ports])
    # 7 series takes VREF in on ordinary balls; UltraScale has a dedicated one.
    reads = [s for s, _ in uses if iostd.get(s.std).vref and s.dir != "out"]
    taken = [s.port for s, p in uses if p.is_vref]
    if reads and taken and bank not in design.internal_vref:
        add("error", "VREF_USED", f"bank {bank} has {reads[0].std} inputs, so its VREF balls must stay free (or list it in internal_vref)", taken)


def _check_pairs(board, add):
    for port, ball in board.ball_of.items():
        s, pin = board.signal_at[ball], board.pin(port)
        if not s.pol or not (pin.is_io or pin.is_gt):
            continue
        if pin.is_io and pin.pol != s.pol:
            add("error", "DIFF_POLARITY", f"{port} is on {ball} ({pin.func}), not a {s.pol} ball", [port])
        mate, partner = board.pin(s.mate), board.package.partner(pin)
        if s.pol == "P" and mate and mate != partner:
            add("error", "DIFF_PAIR", f"{port}/{s.mate} are on {ball}/{mate.ball}, which are not a P/N pair", [port, s.mate])


def _check_clocks(banks, add):
    for uses in banks.values():
        for s, p in uses:
            if s.clock and not p.clock_capable:
                add("error", "CLOCK_PIN", f"{s.port} is on {p.ball} ({p.func}), which is not clock-capable", [s.port])
            elif s.clock and not s.pol and p.pol != "P":
                add("error", "CLOCK_N_SIDE", f"{s.port} is single-ended, so it must use the P ball of a clock-capable pair, "
                    f"not {p.ball}", [s.port])
