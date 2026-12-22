# xilinx-ballout-tools

Plan, check and draw pinouts for AMD/Xilinx FPGAs. You describe the interfaces in a short YAML file, and `ballout`
picks the balls, verifies them against the vendor rules and draws the result. It is built to be driven by an AI agent
as well as by hand: every command has `--json`, meaningful exit codes, and errors that say what to change.

| Block | What it places | Families |
|---|---|---|
| `dram` | DDR3 / DDR3L (MIG rules), DDR4 (UltraScale memory IP rules) | 7 series / UltraScale(+) |
| `gt` | GTP, GTX, GTH, GTY lanes and reference clocks | all |
| `ioserdes` | source-synchronous LVDS or single-ended links through ISERDES / OSERDES | all |
| `gpio` | LEDs, UARTs, clocks, SPI, headers, any plain I/O | all |
| `qspi` | the configuration flash on its fixed balls | 7 series |

![XC7A100T with one of everything](docs/img/a7_all.png)

## Quick start

```bash
pip install -e ".[test]"
ballout plan examples/a7_all.yaml -o out     # place, check, write everything
ballout check examples/a7_all.yaml out/pinout.csv
pytest
```

```yaml
part: xc7a100tfgg484
vcco: {14: 3.3, 15: 2.5, 16: 2.5}
blocks:
  - {name: ddr3, kind: dram, type: ddr3l, width: 16, edge: left}
  - {name: gtp, kind: gt, lanes: 4}
  - {name: rx, kind: ioserdes, dir: rx, lanes: 8, factor: 8, std: LVDS_25, diff_term: true, edge: right}
  - {name: board, kind: gpio, std: LVCMOS33, signals: {clk100: {clock: true}, led: {count: 4, dir: out}}}
```

`plan` writes:

| File | Use |
|---|---|
| `pinout.csv` | port to ball. The file to edit; `check`, `render` and `plan --keep` read it back |
| `pins.xdc` | Vivado constraints |
| `ballmap.png`, `.pdf` | top view of the package: a region per group, a capsule per differential pair (`--no-pairs` hides those) |
| `report.md`, `.json` | findings, bank usage, a table per block |
| `all_balls.csv` | every ball with its net, for schematic symbols and board scripts |

## Examples

Each image is the unedited `ballmap.png` from `ballout plan examples/<name>.yaml`.

| | |
|---|---|
| ![](docs/img/a7_cameras.png) [`a7_cameras`](examples/a7_cameras.yaml): four LVDS image sensors, DDR3L, PCIe x4 | ![](docs/img/a7_lvds_hub.png) [`a7_lvds_hub`](examples/a7_lvds_hub.yaml): three full-duplex 8-lane LVDS links |
| ![](docs/img/ku035_accelerator.png) [`ku035_accelerator`](examples/ku035_accelerator.yaml): two 72-bit DDR4 channels, PCIe x8, two serial links | ![](docs/img/ku035_adc.png) [`ku035_adc`](examples/ku035_adc.yaml): two 16-lane LVDS ADCs, 32-bit DDR4, GTH x8 |
| ![](docs/img/ku035_ddr4.png) [`ku035_ddr4`](examples/ku035_ddr4.yaml): 72-bit DDR4, GTH x8, LVDS in one HR bank | ![](docs/img/a7_ddr3.png) [`a7_ddr3`](examples/a7_ddr3.yaml): a real board, two x8 DDR3L chips |

## Commands

| Command | Does |
|---|---|
| `ballout banks PART` | banks with type, side, free balls; transceiver quads |
| `ballout pins PART --bank 35 --clock` | look up balls: function, byte lane, pair partner |
| `ballout plan SPEC -o DIR [--keep PINOUT]` | place, check, write. `--keep` leaves existing pins where they are |
| `ballout check SPEC PINOUT` | verify any pinout, including one edited by hand |
| `ballout render SPEC PINOUT -o DIR` | rewrite the XDC, report and map after an edit |

`PART` can also be a spec file. Exit codes: 0 legal, 1 rule errors, 2 bad spec or no solution.

## Parts

`parts/` holds AMD's package files for the XC7A100T-FGG484 and XCKU035-FFVA1156. For another part, download its
package file from AMD ("package pinout files"), save it as `parts/<device><package>pkg.txt`, and use that name as `part`.

## Limits

- `check` covers the rules in [docs/rules.md](docs/rules.md). It does not replace Vivado: before ordering a board, run
  the pinout through the memory IP's pin validation and an I/O DRC.
- It places balls by package geometry. It does not know your board layout, package delays or signal integrity.
- 7 series and UltraScale(+) only. Tested on the two parts above; UltraScale+ and GTX/GTY parts use the same code but
  have not been tried on a real package file.

Docs: [spec reference](docs/spec.md), [rules](docs/rules.md), [agent guide](AGENTS.md).
