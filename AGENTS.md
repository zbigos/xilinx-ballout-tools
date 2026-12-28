# Agent guide

You are defining the pinout of an AMD/Xilinx FPGA. `ballout` does the placement and the rule checking; you decide what
the board needs and judge the result. Never invent ball names or bank facts: look them up with the commands below.

## Workflow

1. **Collect the facts.** Exact part and package, each interface (width, chips, lane count, rate), I/O voltages, and
   which side of the FPGA each connector or memory sits on. Ask the user for anything that changes the pinout and
   that you cannot find. The board side is the one people forget to mention.
2. **Look at the part.** `ballout banks PART --json` gives bank types, sides, columns and transceiver quads.
   For DRAM, `ballout lanes PART --json` lists every byte lane (DQ group) and whether a byte fits in it.
   Add `--map lanes.png` for a picture, to look at yourself or show the user.
   If there is no package file for the part, see [Getting a package file](#getting-a-package-file). Do not substitute a
   similar part.
3. **Write a spec** (`docs/spec.md`). Start loose: name, kind, size, `edge`. Leave banks and lanes to the planner.
   Give every `dram` block `sys_clk: true`, unless its clock comes from another block. A board clock listed only under
   `gpio` can end up in an I/O column where the memory controller cannot use it.
4. **Plan.** `ballout plan spec.yaml -o out --json`. Read `findings`, and `mean_depth` / `max_depth` per block
   (ball rows from the board edge; lower escapes more easily).
5. **Look at `out/ballmap.png`.** Check that groups face the right way and do not cross or enclose each other.
   Numbers alone do not show this.
6. **Refine** with `edge`, `near`, `bank`, `byte_lanes` or `pins`, one change at a time. Compare depths.
7. **Get the package delays** if anything needs length matching: [Getting package delays](#getting-package-delays).
8. **Hand over** `pins.xdc`, `ballmap.png`, `report.md` and `delays.csv`, with the open points: assumed voltages, warnings, and that
   Vivado (memory IP pin validation and I/O DRC) has not confirmed it.

## Getting a package file

`parts/` needs AMD's package pinout file for the exact device and package, named `<device><package>pkg.txt` in lower
case, without speed or temperature grade: XC7A100T-2FGG484I is `xc7a100tfgg484pkg.txt`.

AMD publishes one ZIP per family, holding the files of every device in it:

| Family | Page to give the user |
|---|---|
| All families | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files.html |
| Artix-7 | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/artix-7-package-device-pinout-files.html |
| Kintex-7 | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/kintex-7-package-device-pinout-files.html |
| Virtex-7 | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/virtex-7-package-device-pinout-files.html |
| Spartan-7 | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/spartan-7-package-device-pinout-files.html |
| Artix, Kintex, Virtex UltraScale and UltraScale+ | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/ultrascale-package-device-pinout-files.html |
| Zynq-7000 | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/zynq-7000-package-device-pinout-files.html |
| Zynq UltraScale+ | https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/zynq-ultrascale-plus-package-device-pinout-files.html |

1. If you cannot download it yourself, give the user the family's link and the exact file name to look for in the ZIP.
   Ask for the `.txt`, not the `.csv`.
2. Put the file in `parts/`, or anywhere else and set `package_file` in the spec.
3. Run `ballout banks <device><package>` and compare the bank and quad counts with the data sheet before planning.

Versal, and families before the 7 series, are not supported.

## Getting package delays

`delays.csv` needs `parts/<device><package>_delays.csv`, which only Vivado can produce. Get it before handing over any
design with length-matched signals (DRAM, IOSERDES links). It does not affect placement, so never hold up planning for
it.

1. If `plan` writes `delays.csv`, the file is there already. If it says `no delays.csv`, carry on.
2. Look for Vivado: `command -v vivado`, then `/opt/Xilinx`, `/tools/Xilinx`, `~/Xilinx` and `C:\Xilinx`.
3. If Vivado is there and you are allowed to run it, run this from the repo. If you are not sure you are allowed, ask
   first.

   ```bash
   vivado -mode batch -nojournal -nolog -source tools/export_delays.tcl -tclargs xcku035ffva1156
   ```

4. Otherwise ask the user to run that command, or to do it from Vivado's Tcl console and send you the file:

   ```tcl
   link_design -part xcku035-ffva1156-2-i
   write_csv xcku035ffva1156_delays.csv
   ```

   Give them the command with their own part filled in. Any speed grade works, because the package is the same.
5. Run `ballout render` (or `plan --keep`) again to write `delays.csv`. Pins do not move.

If nobody can run Vivado, hand over without `delays.csv` and say it is missing. Never estimate delays or borrow them
from another part. `ballout` exports delays but does not check lengths.

## Changing an existing pinout

- After layout has started, always pass `--keep out/pinout.csv`, so routed pins do not move.
- To swap pins, edit the `ball` column in `pinout.csv` (the other columns are informational), then run `ballout check`,
  then `ballout render`. Do not edit `pins.xdc`: it is generated.
- To make a choice permanent, put it under `pins:` in the spec.

| Safe to swap | Not safe |
|---|---|
| DQ bits within a byte (DDR4 write CRC needs care) | DQ between bytes, DQS or DM onto other balls |
| Whole bytes, with their DQS and DM | P and N of any pair |
| Address/command signals among themselves | CK off a P/N pair |
| Link lanes within a bank, if the RTL reorders them | A receive clock off a clock-capable pair |

## Results

- Exit code 0: legal. 1: rule errors, listed in `findings` with `rule`, `ports` and `balls`. 2: bad spec or no solution;
  `error` says what ran out.
- Never report a pinout with errors as done, and never silence one by deleting the block or port that caused it.
- "No solution" is a real answer. Say which resource ran out and offer the options: another bank voltage, a narrower
  interface, a bigger package.

## Working on this repo

- Where things are, in `ballout/`:

  | File | Holds |
  |---|---|
  | `package.py`, `delays.py` | reading AMD's package files and Vivado's delay export |
  | `iostd.py` | the I/O standards |
  | `model.py` | shared types: `Signal`, `Finding`, `Design`, and `Board`, which knows what sits on each ball |
  | `spec.py` | YAML spec to `Design` |
  | `planner.py` | locks, `--keep` and the placement order |
  | `checks.py` | the rules for every design |
  | `blocks/base.py` | `Block`, the base class of every interface |
  | `blocks/gt.py`, `ioserdes.py`, `gpio.py`, `qspi.py` | one interface each |
  | `blocks/dram/` | `block.py` options and signals, `lanes.py` byte lanes, `planning.py` placement, `checking.py` rules |
  | `outputs.py`, `render.py` | the files written: tables, XDC and report; the ball map |
  | `lanes.py`, `render_lanes.py` | the byte lane table and its map |
  | `cli.py` | the commands |

- Tests are grouped the same way in `tests/`; `helpers.py` has the example blocks and shortcuts they share.
- No Python file over 350 lines, tests included; aim for 250. `tests/test_repo.py` enforces the limit. When a file
  outgrows it, split it by subject, as `blocks/dram/` is, rather than squeezing lines.
- A block's `check()` must judge a pinout on its own and never call or trust `place()`. That separation is what makes
  hand edits safe. In `blocks/dram/`, `checking.py` never imports `planning.py`.
- A new interface is a `Block` subclass with `signals`, `place` and `check`, registered in `blocks/__init__.py`. All three
  are abstract: an interface without rules of its own says so with a `check` that returns `[]`.
- Every rule needs a test that breaks it, an entry in `docs/rules.md` and, where possible, the AMD document it is from.
- After changing an example or the drawing, re-run `plan` on it, copy the map to `docs/img/` and update its config in the README.
- Keep the type hints: `mypy --strict ballout` (with `types-PyYAML`) should pass.
- Run `pytest` before committing. `tests/golden_a7_ddr3.csv` is a real board: if it changes, the change is a bug unless
  you can explain it.
