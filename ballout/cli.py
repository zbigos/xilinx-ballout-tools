"""Command line. Exit codes: 0 = pinout is legal, 1 = rule errors, 2 = bad spec or no solution."""
import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import outputs, spec
from .checks import check
from .lanes import COLUMNS, lane_table
from .model import Board, Design, PlanError
from .planner import plan


def _show(args: argparse.Namespace, data: Any, text: str) -> None:
    print(json.dumps(data, indent=1) if args.json else text)


def _table(rows: list[dict[str, Any]], columns: list[str]) -> str:
    cells = [columns] + [["" if r[c] is None else str(r[c]) for c in columns] for r in rows]
    width = [max(len(row[i]) for row in cells) for i in range(len(columns))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, width)).rstrip() for row in cells)


def _lookup_board(args: argparse.Namespace) -> Board:
    """The board to look things up on: a spec file or just a part name, plus --pinout if given."""
    if Path(args.target).suffix in (".yaml", ".yml"):
        design = spec.load(args.target)
    elif args.pinout:
        raise ValueError("--pinout needs a spec file: a part name alone does not say what the ports are")
    else:
        design = Design(spec.find_package(args.target), [])
    return Board.from_pinout(design, outputs.read_pinout(args.pinout) if args.pinout else {})


def cmd_banks(args: argparse.Namespace) -> int:
    board = _lookup_board(args)
    package = board.package
    banks = outputs.bank_table(board)
    quads = {}
    for quad, contents in package.gt.items():
        channels = list(contents.channels.values())
        quads[quad] = dict(channels=len(channels), refclks=len(contents.refclk), type=channels[0]["txp"].io_type)
    rows = [row | dict(bank=bank, used_by=" ".join(f"{block}:{n}" for block, n in row["used_by"].items()))
            for bank, row in banks.items()]
    lines = [f"{package.name} ({package.family})",
             _table(rows, ["bank", "type", "column", "side", "pins", "usable", "vcco", "used_by"])]
    lines += [f"quad {quad}: {q['channels']} {q['type']} channels, {q['refclks']} reference clocks"
              for quad, q in quads.items()]
    _show(args, dict(part=package.name, family=package.family, banks=banks, quads=quads), "\n".join(lines))
    return 0


def cmd_pins(args: argparse.Namespace) -> int:
    board = _lookup_board(args)
    package = board.package
    wanted = {package.ball_name(ball, "--ball") for ball in args.ball or []}
    rows = []
    for p in package.pins:
        if ((wanted and p.ball not in wanted)
                or (args.bank is not None and p.bank != args.bank)
                or (args.lane is not None and p.lane != args.lane)
                or (args.clock and not p.clock_capable)
                or (args.free and not board.usable(p))):
            continue
        signal, partner = board.signal_at.get(p.ball), package.partner(p)
        rows.append(dict(ball=p.ball, function=p.func, bank=p.bank, type=p.io_type, lane=p.lane,
                         partner=partner.ball if partner else None, clock=p.clock_capable,
                         port=signal.port if signal else None))
    _show(args, rows, _table(rows, ["ball", "function", "bank", "type", "lane", "partner", "clock", "port"]))
    return 0


def cmd_lanes(args: argparse.Namespace) -> int:
    board = _lookup_board(args)
    rows = lane_table(board, args.bank)
    if args.map:
        from .render_lanes import draw_lanes            # matplotlib is slow to import
        draw_lanes(board, rows, Path(args.map))
    text = [{key: " ".join(value) if isinstance(value, list) else value for key, value in row.items()} for row in rows]
    _show(args, rows, _table(text, COLUMNS))
    return 0


def _judge(design: Design, pinout: dict[str, str]) -> tuple[Board, dict[str, Any]]:
    """(board, summary with findings) of a pinout."""
    board = Board.from_pinout(design, pinout)
    return board, outputs.summary(design, board, check(design, pinout))


def _verdict(summ: dict[str, Any]) -> str:
    """The findings, one line per block and the totals, for people."""
    lines = [f"{f['level']:7} {f['rule']}: {f['message']}" for f in summ["findings"]]
    lines += [f"{name}: {b['pins']} pins, banks {b['banks']}, {b['edge']} edge, mean depth {b['mean_depth']}, "
              f"max {b['max_depth']}" for name, b in summ["blocks"].items()]
    lines.append(f"{'OK' if summ['ok'] else 'NOT LEGAL'}: {summ['errors']} error(s), {summ['warnings']} warning(s)")
    return "\n".join(lines)


def _write_views(design: Design, board: Board, summ: dict[str, Any], out: Path, pairs: bool) -> None:
    """Everything that follows from the pinout, so all files except pinout.csv."""
    from .render import draw            # matplotlib is slow to import
    outputs.write_all_balls(board, out / "all_balls.csv")
    if design.package.delays:
        outputs.write_delays(board, out / "delays.csv")
    outputs.write_xdc(design, board, out / "pins.xdc")
    outputs.write_report(design, board, summ, out / "report.md")
    (out / "report.json").write_text(json.dumps(summ, indent=1) + "\n")
    draw(design, board, out / "ballmap.png", pairs)


def cmd_plan(args: argparse.Namespace) -> int:
    design = spec.load(args.spec)
    keep = outputs.read_pinout(args.keep) if args.keep else None
    board, summ = _judge(design, plan(design, keep))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    outputs.write_pinout(board, out / "pinout.csv")
    _write_views(design, board, summ, out, args.pairs)
    text = f"wrote {out}/\n"
    if not design.package.delays:
        text += (f"no delays.csv: there is no parts/{design.package.name}_delays.csv "
                 "(see Getting package delays in AGENTS.md)\n")
    _show(args, summ, text + _verdict(summ))
    return 0 if summ["ok"] else 1


def cmd_check(args: argparse.Namespace) -> int:
    _, summ = _judge(spec.load(args.spec), outputs.read_pinout(args.pinout))
    _show(args, summ, _verdict(summ))
    return 0 if summ["ok"] else 1


def cmd_render(args: argparse.Namespace) -> int:
    design = spec.load(args.spec)
    board, summ = _judge(design, outputs.read_pinout(args.pinout))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_views(design, board, summ, out, args.pairs)
    _show(args, dict(out=str(out), ok=summ["ok"], errors=summ["errors"]), f"wrote {out}/ ({summ['errors']} error(s))")
    return 0 if summ["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ballout", description="Plan, check and draw AMD/Xilinx FPGA pinouts. "
                                 "Exit codes: 0 legal, 1 rule errors, 2 bad spec or no solution.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name: str, fn: Callable[[argparse.Namespace], int], help: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help)
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(fn=fn)
        return p

    p = command("banks", cmd_banks, "list I/O banks and transceiver quads")
    p.add_argument("target", help="part name or spec.yaml")
    p.add_argument("--pinout", help="also show what is used (needs a spec)")

    p = command("pins", cmd_pins, "look up balls")
    p.add_argument("target", help="part name or spec.yaml")
    p.add_argument("--pinout", help="also show the ports (needs a spec)")
    p.add_argument("--ball", nargs="+", metavar="B")
    p.add_argument("--bank", type=int)
    p.add_argument("--lane", type=int)
    p.add_argument("--clock", action="store_true", help="clock-capable only")
    p.add_argument("--free", action="store_true", help="only balls the planner may still use")

    p = command("lanes", cmd_lanes, "list byte lanes: DQS, DM and DQ balls, and whether a DRAM byte fits")
    p.add_argument("target", help="part name or spec.yaml")
    p.add_argument("--pinout", help="also show what is used (needs a spec)")
    p.add_argument("--bank", type=int)
    p.add_argument("--map", metavar="FILE", help="also draw the lanes on the package, e.g. lanes.png")

    p = command("plan", cmd_plan, "place every signal, check the result, write all outputs")
    p.add_argument("spec")
    p.add_argument("--keep", metavar="PINOUT", help="keep these assignments and place only what is missing")

    p = command("check", cmd_check, "verify a pinout, including one edited by hand")
    p.add_argument("spec")
    p.add_argument("pinout")

    p = command("render", cmd_render, "rewrite XDC, report and ball map from an edited pinout")
    p.add_argument("spec")
    p.add_argument("pinout")

    for name in ("plan", "render"):
        p = sub.choices[name]
        p.add_argument("-o", "--out", default="out")
        p.add_argument("--no-pairs", dest="pairs", action="store_false",
                       help="do not outline differential pairs on the ball map")

    args = ap.parse_args(argv)
    try:
        return int(args.fn(args))
    except (PlanError, ValueError, OSError) as e:
        if args.json:
            print(json.dumps(dict(ok=False, error=str(e))))
        else:
            print(f"error: {e}", file=sys.stderr)
        return 2
