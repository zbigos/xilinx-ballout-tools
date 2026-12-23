"""Command line. Exit codes: 0 = pinout is legal, 1 = rule errors, 2 = bad spec or no solution."""
import argparse
import json
import sys
from pathlib import Path

from . import delays, outputs, spec
from .checks import check
from .model import Board, PlanError
from .planner import plan


def _show(args, data, text):
    print(json.dumps(data, indent=1) if args.json else text)


def _table(rows, columns):
    cells = [columns] + [["" if r[c] is None else str(r[c]) for c in columns] for r in rows]
    width = [max(len(row[i]) for row in cells) for i in range(len(columns))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, width)).rstrip() for row in cells)


def _design(target):
    """A spec file, or just a part name."""
    if Path(target).suffix in (".yaml", ".yml"): return spec.load(target)
    from .model import Design
    return Design(spec.find_package(target), [])


def _board(args, design):
    return outputs.to_board(design, outputs.read_pinout(args.pinout)) if args.pinout else Board(design)


def cmd_banks(args):
    design = _design(args.target)
    banks = outputs.bank_table(design, _board(args, design))
    pk = design.package
    gt = {q: dict(channels=len(v["channels"]), refclks=len(v["refclk"]),
                  type=next(iter(v["channels"].values()))["txp"].io_type) for q, v in pk.gt.items()}
    rows = [dict(bank=b, **{k: v for k, v in r.items() if k != "used_by"},
                 used_by=" ".join(f"{k}:{n}" for k, n in r["used_by"].items())) for b, r in banks.items()]
    text = _table(rows, ["bank", "type", "column", "side", "pins", "usable", "vcco", "used_by"])
    text += "".join(f"\nquad {q}: {v['channels']} {v['type']} channels, {v['refclks']} reference clocks" for q, v in gt.items())
    _show(args, dict(part=pk.name, family=pk.family, banks=banks, quads=gt), f"{pk.name} ({pk.family})\n{text}")
    return 0


def cmd_pins(args):
    design = _design(args.target)
    board, pk = _board(args, design), design.package
    rows = []
    for p in pk.pins:
        if args.bank is not None and p.bank != args.bank: continue
        if args.lane is not None and p.lane != args.lane: continue
        if args.clock and not p.clock_capable: continue
        if args.free and not board.usable(p): continue
        if args.ball and p.ball not in args.ball: continue
        s, mate = board.signal_at.get(p.ball), pk.partner(p)
        rows.append(dict(ball=p.ball, function=p.func, bank=p.bank, type=p.io_type, lane=p.lane,
                         partner=mate.ball if mate else None, clock=p.clock_capable, port=s.port if s else None))
    _show(args, rows, _table(rows, ["ball", "function", "bank", "type", "lane", "partner", "clock", "port"]))
    return 0


def _finish(args, design, pinout, write):
    board, findings = outputs.to_board(design, pinout), check(design, pinout)
    summ = outputs.summary(design, board, findings)
    lines = [f"{f.level:7} {f.rule}: {f.message}" for f in findings]
    lines += [f"{n}: {b['pins']} pins, banks {b['banks']}, {b['edge']} edge, mean depth {b['mean_depth']}, max {b['max_depth']}"
              for n, b in summ["blocks"].items()]
    if write:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        outputs.write_pinout(board, out / "pinout.csv")
        _write_views(design, board, summ, out, args.pairs)
        lines.append(f"wrote {out}/")
        if not design.package.delays:
            lines.append(f"no delays.csv: there is no parts/{design.package.name}_delays.csv "
                         "(see Getting package delays in AGENTS.md)")
    lines.append(f"{'OK' if summ['ok'] else 'NOT LEGAL'}: {summ['errors']} error(s), {summ['warnings']} warning(s)")
    _show(args, summ, "\n".join(lines))
    return 0 if summ["ok"] else 1


def _write_views(design, board, summ, out, pairs):
    from .render import draw
    outputs.write_all_balls(board, out / "all_balls.csv")
    if design.package.delays:
        delays.write(board, out / "delays.csv")
    outputs.write_xdc(design, board, out / "pins.xdc")
    outputs.write_report(design, board, summ, out / "report.md")
    (out / "report.json").write_text(json.dumps(summ, indent=1) + "\n")
    draw(design, board, out / "ballmap.png", pairs)


def cmd_plan(args):
    design = spec.load(args.spec)
    keep = outputs.read_pinout(args.keep) if args.keep else None
    return _finish(args, design, plan(design, keep), write=True)


def cmd_check(args):
    return _finish(args, spec.load(args.spec), outputs.read_pinout(args.pinout), write=False)


def cmd_render(args):
    design, pinout = spec.load(args.spec), outputs.read_pinout(args.pinout)
    board, out = outputs.to_board(design, pinout), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    summ = outputs.summary(design, board, check(design, pinout))
    _write_views(design, board, summ, out, args.pairs)
    _show(args, dict(out=str(out), ok=summ["ok"], errors=summ["errors"]), f"wrote {out}/ ({summ['errors']} error(s))")
    return 0 if summ["ok"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ballout", description="Plan, check and draw AMD/Xilinx FPGA pinouts. "
                                 "Exit codes: 0 legal, 1 rule errors, 2 bad spec or no solution.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(fn=fn)
        return p

    p = command("banks", cmd_banks, "list I/O banks and transceiver quads")
    p.add_argument("target", help="part name or spec.yaml"); p.add_argument("--pinout", help="also show what is used")
    p = command("pins", cmd_pins, "look up balls")
    p.add_argument("target", help="part name or spec.yaml"); p.add_argument("--pinout")
    p.add_argument("--ball", nargs="+", metavar="B"); p.add_argument("--bank", type=int); p.add_argument("--lane", type=int)
    p.add_argument("--clock", action="store_true", help="clock-capable only")
    p.add_argument("--free", action="store_true", help="only balls the planner may still use")
    p = command("plan", cmd_plan, "place every signal, check the result, write all outputs")
    p.add_argument("spec"); p.add_argument("-o", "--out", default="out")
    p.add_argument("--keep", metavar="PINOUT", help="keep these assignments and place only what is missing")
    p = command("check", cmd_check, "verify a pinout, including one edited by hand")
    p.add_argument("spec"); p.add_argument("pinout")
    p = command("render", cmd_render, "rewrite XDC, report and ball map from an edited pinout")
    p.add_argument("spec"); p.add_argument("pinout"); p.add_argument("-o", "--out", default="out")

    for name in ("plan", "render"):
        sub.choices[name].add_argument("--no-pairs", dest="pairs", action="store_false",
                                       help="do not outline differential pairs on the ball map")

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except (PlanError, ValueError, OSError) as e:
        if args.json: print(json.dumps(dict(ok=False, error=str(e))))
        else: print(f"error: {e}", file=sys.stderr)
        return 2
