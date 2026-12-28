# xilinx-ballout-tools

Plan, check and draw pinouts for AMD/Xilinx FPGAs.

Describe the memory, serial links, LVDS buses and plain I/O your board needs in a short YAML file. `ballout` picks the
balls, checks them against the vendor's pinout rules, and writes the constraints, a report and a map of the package.

![Ball map of an XC7A100T with DDR3L, GTP, LVDS links and I/O](docs/img/a7_all.png)

It is built to be driven by an AI agent as well as by hand: every command has `--json` and clear exit codes, errors say
what to change, and [AGENTS.md](AGENTS.md) explains the workflow.

**On this page:** [quick start](#quick-start) · [describing a design](#describing-a-design) ·
[what you get](#what-you-get) · [commands](#commands) ·
[asking about a chip](#asking-about-a-chip) · [all spec keys](#all-spec-keys) · [other parts](#other-parts) ·
[limits](#limits) · [examples](#examples)

## Quick start

Needs Python 3.10 or newer.

```bash
git clone https://github.com/zbigos/xilinx-ballout-tools && cd xilinx-ballout-tools
pip install -e .
ballout plan examples/a7_all.yaml -o out     # then open out/ballmap.png
```

## Describing a design

You say what the board needs, not which ball each signal goes to. Leave something out and the planner decides. Add a
line and it works around you.

```yaml
title: Camera to PCIe bridge on an XC7A100T
part: xc7a100tfgg484
vcco: {13: 2.5, 14: 3.3, 15: 2.5, 16: 2.5}   # supplies the board already fixes
avoid: [N13, N14]                            # balls nothing may touch
pins:                                        # locks; one half of a pair is enough
  clk100: W19
  "cam_p[0]": B20

blocks:
  - name: ddr3                 # 16-bit DDR3L that escapes to the left
    kind: dram
    type: ddr3l
    width: 16
    edge: left
    sys_clk: true              # the memory controller needs its own clock input, near its banks

  - name: pcie                 # four lanes in reverse order, on the second reference clock
    kind: gt
    lanes: 4
    channels: ["216.3", "216.2", "216.1", "216.0"]
    refclk: "216.1"

  - name: cam                  # LVDS receiver, 1:10, terminated on chip, near one corner
    kind: ioserdes
    dir: rx
    lanes: 4
    factor: 10
    std: LVDS_25
    diff_term: true
    near: A22

  - name: link                 # LVDS transmitter with its own forwarded clock
    kind: ioserdes
    dir: tx
    lanes: 8
    std: LVDS_25
    edge: bottom

  - {name: qspi, kind: qspi}

  - name: board
    kind: gpio
    std: LVCMOS33
    signals:
      clk100: {clock: true}
      led: {count: 4, dir: out}
      sync: {diff: true, std: LVDS_25, dir: in}
```

That spec produces this:

![Ball map planned from the spec above](docs/img/readme_spec.png)

### Saying where things go

From loose to tight:

| You write | You get |
|---|---|
| nothing | the closest package edge with room, in a bank whose voltage fits |
| `edge: left` | balls that escape to that side of the package |
| `near: A22` | balls gathered around ball A22, for example next to a connector |
| `bank: 15`, `banks: [34, 35]`, `quad: 224` | that bank or transceiver quad |
| `byte_lanes: [35.T3, 35.T0]`, `channels: ["216.3", ...]` | the exact lane for each byte or serial lane |
| `pins: {port: ball}` | that exact ball |

### What you don't have to say

- Strobes go on DQS pairs, and receive clocks on clock-capable pairs.
- Address and command stay in one bank, and bytes follow the fly-by order.
- Banks never mix voltages.
- VREF, DCI and configuration balls stay free.

If a spec can't be met, the error says what ran out.

### Changing it later

`ballout plan spec.yaml --keep out/pinout.csv` adds or removes interfaces and leaves every pin you already have where it
is. You can also move pins by hand in `pinout.csv`, then run `check` and `render`.

## What you get

| File | Use |
|---|---|
| `pinout.csv` | which ball each port is on. This is the file to edit |
| `pins.xdc` | Vivado constraints |
| `ballmap.png`, `ballmap.pdf` | top view of the package, with a region per group and an outline around each differential pair |
| `report.md`, `report.json` | rule findings, bank usage, and a table per interface |
| `all_balls.csv` | every ball of the package with its net, for schematic symbols and board scripts |
| `delays.csv` | package trace delay of every port in ps, for length matching in your layout tool or checker |

The top of `report.md` for the spec above ([full report](docs/readme_report.md)):

![Top of the report for the spec above](docs/img/readme_report.png)

## Commands

| Command | Does |
|---|---|
| `ballout plan SPEC -o DIR` | place everything, check it, write the files above |
| `ballout check SPEC PINOUT` | check any `pinout.csv`, including one edited by hand |
| `ballout render SPEC PINOUT -o DIR` | rewrite the other files after an edit |
| `ballout banks PART` | list I/O banks and transceiver quads |
| `ballout lanes PART --bank 35` | list byte lanes (DQ groups): DQS, DM and DQ balls, and whether a DRAM byte still fits |
| `ballout pins PART --bank 35 --clock` | look up balls: function, byte lane, pair partner |

`PART` can be a part name or a spec file. Exit codes: 0 legal, 1 rule errors, 2 bad spec or no solution. The rules are
listed in [docs/rules.md](docs/rules.md).

## Asking about a chip

You can look around a part before writing any spec:

| Question | Command |
|---|---|
| Which banks and transceivers does it have? | `ballout banks xc7a100tfgg484` |
| Which DQ groups does it have, and where does a DRAM byte fit? | `ballout lanes xc7a100tfgg484 --map lanes.png` |
| Which clock-capable balls are in bank 35? | `ballout pins xc7a100tfgg484 --bank 35 --clock` |
| What is ball P5? | `ballout pins xc7a100tfgg484 --ball P5` |

`lanes` prints a table, and `--map` draws it. Each colour is one DQ group:

![Byte lanes of the XC7A100T-FGG484](docs/img/lanes_a7.png)

Grey groups can't take a DRAM byte. Here they hold configuration balls, which stay free unless the spec sets
`use_config_pins`. Pass a spec and `--pinout` instead of a part name to see which groups a design uses and which are
still open.

## All spec keys

Defaults are in the [spec reference](docs/spec.md). Unknown keys are errors, so typos don't pass silently.

### Whole design

Top level of the file.

| Key | Example values | Meaning |
|---|---|---|
| `part` | `xc7a100tfgg484` | device and package |
| `package_file` | `my/part.txt` | a package file somewhere else, instead of `part` |
| `title` | text | heading for the map and report |
| `vcco` | `{14: 3.3, 15: 2.5}` | bank voltages the board fixes |
| `internal_vref` | `[34, 35]` | banks with internal VREF, which frees their VREF balls |
| `avoid` | `[N13, N14]` | balls nothing may use |
| `use_config_pins` | `true` | allow dual-purpose configuration balls |
| `pins` | `{clk100: W19}` | lock a port to a ball |
| `blocks` | list | the interfaces below |

### Every block

These work on every kind of interface; `name` and `kind` are required.

| Key | Example values | Meaning |
|---|---|---|
| `name` | `ddr3` | names the block and its ports |
| `kind` | `dram`, `gt`, `ioserdes`, `gpio`, `qspi` | type of interface |
| `edge` | `left`, `right`, `top`, `bottom` | package side to escape from |
| `near` | `A22` | a ball to gather around, instead of an edge |

### `dram`

DDR3 and DDR3L on 7 series, DDR4 on UltraScale and UltraScale+.

| Key | Example values | Meaning |
|---|---|---|
| `type` | `ddr3`, `ddr3l`, `ddr4` | memory type |
| `width` | `16` | data bits, in steps of 8 |
| `addr_bits` | `15` | address lines |
| `bg_bits` | `2` | DDR4 bank group bits |
| `dm` | `false` | leave out the data mask |
| `sys_clk` | `true` | also place the controller's system clock input, in the I/O column where it has to be |
| `banks` | `[66, 67, 68]` | banks it may use |
| `addr_bank` | `34` | bank for address/command |
| `addr_lanes` | `[0, 1, 2]` | byte lanes for address/command |
| `byte_lanes` | `[35.T3, 35.T0]` | lane of each data byte, byte 0 first |
| `addr_near` | `[0, 17]` | column and row the address balls gather around |
| `dci_cascade` | `true` | free the DCI reference balls |
| `prefix` | `c0_ddr4_` | port name prefix |

### `gt`

GTP, GTX, GTH and GTY transceivers.

| Key | Example values | Meaning |
|---|---|---|
| `lanes` | `4` | number of lanes |
| `quad` | `224` | first quad |
| `channels` | `["216.3", "216.2"]` | exact channel of each lane, lane 0 first |
| `refclk` | `"216.1"`, `none` | reference clock input |
| `share_refclk` | `pcie` | use another `gt` block's reference clock |

### `ioserdes`

Source-synchronous links through ISERDES and OSERDES.

| Key | Example values | Meaning |
|---|---|---|
| `dir` | `rx`, `tx` | direction |
| `lanes` | `8` | number of data lanes |
| `std` | `LVDS_25` | I/O standard |
| `factor` | `10` | serialisation, 1:10 |
| `rate` | `ddr`, `sdr` | data rate |
| `diff` | `false` | single-ended lanes |
| `diff_term` | `true` | on-chip termination |
| `clock` | `false` | no forwarded clock |
| `clocking` | `bufio`, `mmcm` | keep data in the clock's bank, or let it spread |
| `bank` | `15` | bank to use |

### `gpio`

Everything else.

| Key | Example values | Meaning |
|---|---|---|
| `signals` | `{led: 4}` | port names, each with a count or the keys below |
| `std` | `LVCMOS33` | default I/O standard |
| `dir` | `in`, `out`, `inout` | default direction |
| `banks` | `[14, 15]` | banks it may use |

### Each `gpio` signal

Instead of a plain count, a signal can be a mapping with these keys.

| Key | Example values | Meaning |
|---|---|---|
| `count` | `4` | make a bus |
| `std` | `LVCMOS18` | its own I/O standard |
| `dir` | `out` | its own direction |
| `clock` | `true` | needs a clock-capable ball |
| `diff` | `true` | P/N pair |
| `diff_term` | `true` | on-chip termination |

### `qspi`

Reserves the configuration flash balls on 7 series. No keys of its own: the silicon fixes the balls.

## Other parts

The repo includes the XC7A100T-FGG484 and XCKU035-FFVA1156. To add another 7 series, UltraScale or UltraScale+ part:

1. Download the ZIP for its family from
   [AMD's package pinout files page](https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files.html).
   [AGENTS.md](AGENTS.md#getting-a-package-file) has direct links per family.
2. Copy `<device><package>pkg.txt` into `parts/`, for example `xc7k325tffg900pkg.txt`.
3. Set `part: xc7k325tffg900`.
4. For `delays.csv`, export the package delays with Vivado. AMD's ZIP doesn't include them, and the repo only has them
   for the XC7A100T:

   ```bash
   vivado -mode batch -nojournal -nolog -source tools/export_delays.tcl -tclargs xc7k325tffg900
   ```

## Limits

- **It doesn't replace Vivado.** Before ordering a board, run the pinout through the memory IP's pin validation and an
  I/O DRC.
- **It works from package geometry.** It doesn't know your board layout, package delays or signal integrity.
- **Tested on the two included parts.** GTX, GTY and UltraScale+ parts use the same code but haven't been tried on a full
  package file.

## Examples

Each map is the unedited output of `ballout plan` on the config shown above it.

### One of everything

An XC7A100T with DDR3L, four GTP lanes, an 8-lane LVDS link in each direction, the config flash and plain I/O.

[`examples/a7_all.yaml`](examples/a7_all.yaml)

```yaml
# One of everything on an XC7A100T: DRAM, transceivers, an LVDS link in each direction, plain I/O.
title: XC7A100T with DDR3L, GTP, LVDS links and I/O
part: xc7a100tfgg484
vcco: {14: 3.3, 15: 2.5, 16: 2.5}

blocks:
  - {name: ddr3, kind: dram, type: ddr3l, width: 16, edge: left, sys_clk: true}
  - {name: gtp, kind: gt, lanes: 4}
  - {name: rx, kind: ioserdes, dir: rx, lanes: 8, factor: 8, std: LVDS_25, diff_term: true, edge: right}
  - {name: tx, kind: ioserdes, dir: tx, lanes: 8, factor: 8, std: LVDS_25, edge: right}
  - {name: qspi, kind: qspi}
  - name: board
    kind: gpio
    std: LVCMOS33
    signals:
      clk100: {clock: true}
      uart_tx: {dir: out}
      uart_rx: {dir: in}
      led: {count: 4, dir: out}
```

![One of everything: ball map](docs/img/a7_all.png)

### Four LVDS cameras

Each sensor sends its own clock, so each link gets a clock-capable pair in the same bank as its data.

[`examples/a7_cameras.yaml`](examples/a7_cameras.yaml)

```yaml
# Four LVDS image sensors into an XC7A100T, frame buffer in one x16 DDR3L chip, PCIe x4 out.
# Each sensor has its own forwarded clock, so each link needs a clock-capable pair in its own bank.
title: "XC7A100T: 4 LVDS cameras, DDR3L, PCIe x4"
part: xc7a100tfgg484
vcco: {13: 2.5, 14: 3.3, 15: 2.5, 16: 2.5}

blocks:
  - {name: ddr3, kind: dram, type: ddr3l, width: 16, edge: left, sys_clk: true}
  - {name: pcie, kind: gt, lanes: 4}
  - {name: cam0, kind: ioserdes, dir: rx, lanes: 4, factor: 10, std: LVDS_25, diff_term: true, bank: 16, edge: top}
  - {name: cam1, kind: ioserdes, dir: rx, lanes: 4, factor: 10, std: LVDS_25, diff_term: true, bank: 16, edge: right}
  - {name: cam2, kind: ioserdes, dir: rx, lanes: 4, factor: 10, std: LVDS_25, diff_term: true, bank: 15, edge: right}
  - {name: cam3, kind: ioserdes, dir: rx, lanes: 4, factor: 10, std: LVDS_25, diff_term: true, bank: 13, edge: bottom}
  - {name: qspi, kind: qspi}
  - name: board
    kind: gpio
    std: LVCMOS33
    signals: {clk100: {clock: true}, perst_n: {dir: in}, i2c_scl: {}, i2c_sda: {}}
```

![Four LVDS cameras: ball map](docs/img/a7_cameras.png)

### LVDS hub

Three full-duplex 8-lane links and no memory.

[`examples/a7_lvds_hub.yaml`](examples/a7_lvds_hub.yaml)

```yaml
# LVDS hub: three full-duplex 8-lane links, no memory. Link b spans banks 15 and 13, because
# bank 15 is short of balls once its configuration pins are kept free.
title: "XC7A100T: LVDS hub, 3 full-duplex x8 links"
part: xc7a100tfgg484
vcco: {13: 2.5, 14: 3.3, 15: 2.5, 16: 2.5, 35: 2.5}

blocks:
  - {name: a_rx, kind: ioserdes, dir: rx, lanes: 8, std: LVDS_25, diff_term: true, bank: 16, edge: right}
  - {name: a_tx, kind: ioserdes, dir: tx, lanes: 8, std: LVDS_25, bank: 16, edge: top}
  - {name: b_rx, kind: ioserdes, dir: rx, lanes: 8, std: LVDS_25, diff_term: true, bank: 15, edge: right}
  - {name: b_tx, kind: ioserdes, dir: tx, lanes: 8, std: LVDS_25, bank: 13, edge: bottom}
  - {name: c_rx, kind: ioserdes, dir: rx, lanes: 8, std: LVDS_25, diff_term: true, bank: 35, near: A1}
  - {name: c_tx, kind: ioserdes, dir: tx, lanes: 8, std: LVDS_25, bank: 35, near: R1}
  - {name: qspi, kind: qspi}
  - {name: board, kind: gpio, std: LVCMOS33, signals: {clk100: {clock: true}, led: {count: 4, dir: out}}}
```

![LVDS hub: ball map](docs/img/a7_lvds_hub.png)

### A real board

Two x8 DDR3L chips. Here the byte lanes and some balls are fixed by hand instead of left to the planner.

[`examples/a7_ddr3.yaml`](examples/a7_ddr3.yaml)

```yaml
# The original board: XC7A100T with two x8 DDR3L chips on the left edge.
title: XC7A100T, 2 x8 DDR3L (16 bit)
part: xc7a100tfgg484
vcco: {34: 1.35, 35: 1.35, 14: 3.3, 16: 3.3}

pins: {clk100: W19, ddr3_sys_clk_p: H4, uart_tx: F13, uart_rx: F14}

blocks:
  - name: ddr3
    kind: dram
    type: ddr3l
    width: 16
    edge: left
    addr_bank: 34
    addr_lanes: [0, 1, 2]
    byte_lanes: [35.T3, 35.T0]    # byte 0 (U2) next to the address block, byte 1 (U3) above it
    addr_near: [0, 17]
    sys_clk: true                 # clk100 cannot do this job: bank 14 is in the other I/O column
  - {name: qspi, kind: qspi}
  - name: board
    kind: gpio
    std: LVCMOS33
    signals:
      clk100: {clock: true}
      uart_tx: {dir: out}
      uart_rx: {dir: in}
```

![A real board: ball map](docs/img/a7_ddr3.png)

### 72-bit DDR4

One DDR4 channel, eight GTH lanes, and an LVDS link in each direction sharing one HR bank.

[`examples/ku035_ddr4.yaml`](examples/ku035_ddr4.yaml)

```yaml
# XCKU035 with a 72-bit DDR4 channel on x16 chips, 8 GTH lanes and an LVDS link.
title: XCKU035, 72-bit DDR4, 8 GTH, LVDS
part: xcku035ffva1156
vcco: {64: 2.5}

blocks:
  - {name: ddr4, kind: dram, type: ddr4, width: 72, bg_bits: 1, banks: [66, 67, 68], edge: top, sys_clk: true}
  - {name: gth, kind: gt, lanes: 8}
  - {name: rx, kind: ioserdes, dir: rx, lanes: 8, factor: 8, std: LVDS_25, diff_term: true, bank: 64}
  - {name: tx, kind: ioserdes, dir: tx, lanes: 8, factor: 8, std: LVDS_25, bank: 64}
  - name: misc
    kind: gpio
    std: LVCMOS25
    banks: [64]
    signals: {rst_n: {dir: in}, led: {count: 4, dir: out}}
```

![72-bit DDR4: ball map](docs/img/ku035_ddr4.png)

### Accelerator card

Two 72-bit DDR4 channels, PCIe x8 and two 4-lane serial links.

[`examples/ku035_accelerator.yaml`](examples/ku035_accelerator.yaml)

```yaml
# Accelerator card: two 72-bit DDR4 channels, PCIe x8 and two 4-lane serial links.
title: "XCKU035: 2 x 72-bit DDR4, PCIe x8, 2 serial links x4"
part: xcku035ffva1156
vcco: {64: 2.5}

blocks:
  - {name: ch0, kind: dram, type: ddr4, width: 72, banks: [66, 67, 68], edge: top, sys_clk: true}
  - {name: ch1, kind: dram, type: ddr4, width: 72, banks: [44, 45, 46], edge: bottom, sys_clk: true}
  - {name: pcie, kind: gt, lanes: 8, quad: 224}
  - {name: link0, kind: gt, lanes: 4, quad: 226}
  - {name: link1, kind: gt, lanes: 4, quad: 227}
  - name: misc
    kind: gpio
    std: LVCMOS25
    banks: [64]
    signals: {perst_n: {dir: in}, i2c_scl: {}, i2c_sda: {}, led: {count: 8, dir: out}}
```

![Accelerator card: ball map](docs/img/ku035_accelerator.png)

### Data acquisition

Two 16-lane LVDS ADCs on 1.8 V HP banks, a 32-bit DDR4 buffer and an 8-lane uplink.

[`examples/ku035_adc.yaml`](examples/ku035_adc.yaml)

```yaml
# Data acquisition: two LVDS ADCs on 1.8 V HP banks, a 32-bit DDR4 buffer and an 8-lane serial uplink.
title: "XCKU035: 2 LVDS ADCs x16, 32-bit DDR4, GTH x8"
part: xcku035ffva1156
vcco: {47: 1.8, 48: 1.8, 64: 2.5}

blocks:
  - {name: ddr4, kind: dram, type: ddr4, width: 32, edge: top, sys_clk: true}
  - {name: uplink, kind: gt, lanes: 8}
  - {name: adc0, kind: ioserdes, dir: rx, lanes: 16, factor: 8, std: LVDS, diff_term: true, bank: 48, edge: right}
  - {name: adc1, kind: ioserdes, dir: rx, lanes: 16, factor: 8, std: LVDS, diff_term: true, bank: 47, edge: right}
  - name: ctrl
    kind: gpio
    std: LVCMOS25
    banks: [64]
    signals: {ref_clk: {clock: true, diff: true, std: LVDS_25}, spi: 8, led: {count: 4, dir: out}}
```

![Data acquisition: ball map](docs/img/ku035_adc.png)
