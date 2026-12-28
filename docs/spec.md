# Spec reference

A spec is one YAML file. Unknown keys are errors, so typos do not pass silently.

## Top level

| Key | Meaning |
|---|---|
| `part` | device and package, e.g. `xc7a100tfgg484`; needs `parts/<part>pkg.txt` |
| `package_file` | path to a package file, relative to the spec (instead of `part`) |
| `title` | heading of the report and the map |
| `vcco` | `{bank: volts}` fixed by the board. Other banks take the voltage of the first block placed there |
| `internal_vref` | banks that use INTERNAL_VREF, which frees their VREF balls |
| `avoid` | balls nothing may use |
| `use_config_pins` | `true` lets the planner use dual-purpose configuration pins (default: keep them free) |
| `pins` | `{port: ball}` locks. Half of a differential pair is enough. They win over `--keep` |
| `blocks` | the interfaces, below |

Quote ports with an index: `"ddr3_dqs_p[0]": P5`.

## Every block

| Key | Meaning |
|---|---|
| `name`, `kind` | required. Ports are named after the block |
| `edge` | `left`, `right`, `top`, `bottom`: the package side to escape from. Default: whichever is closest |
| `near` | a ball to gather around, instead of an edge |

## dram

| Key | Default | Meaning |
|---|---|---|
| `type` | required | `ddr3`, `ddr3l` (7 series) or `ddr4` (UltraScale) |
| `width` | required | data bits, a multiple of 8 |
| `addr_bits` | 16 / 17 | address lines. For DDR4, 17 includes WE, CAS and RAS as A14 to A16 |
| `bg_bits` | 1 | DDR4 bank group bits: 1 for x16 chips, 2 for x8 |
| `dm` | true | data mask |
| `sys_clk` | false | also place the controller's differential system clock, an input from an oscillator (not CK, which goes to the DRAM). Without it, `check` warns unless another clock input sits in the same I/O column |
| `banks` | any | banks the interface may use; it takes up to three adjacent ones from the list |
| `addr_bank`, `addr_lanes` | any | e.g. `34` and `[0, 1, 2]` |
| `byte_lanes` | any | lane of each byte, byte 0 first: `[35.T3, 35.T0]` |
| `addr_near` | automatic | `[column, row]` the address balls gather around |
| `dci_cascade` | false | allow use of the VRP balls |
| `prefix` | `<name>_` | port prefix |

Bytes are numbered along the edge from the address end, which is the fly-by order.

## gt

| Key | Default | Meaning |
|---|---|---|
| `lanes` | required | more than four continue in the next quad |
| `quad` | any | first quad |
| `channels` | in order | explicit order, lane 0 first: `["216.3", "216.2"]` |
| `refclk` | `auto` | `"216.1"`, or `none` |
| `share_refclk` | | name of another `gt` block whose clock this one uses; it needs its own `refclk` |

Ports: `<name>_txp[i]`, `_txn`, `_rxp`, `_rxn`, `<name>_refclk_p/n`.

## ioserdes

| Key | Default | Meaning |
|---|---|---|
| `dir`, `lanes`, `std` | required | `rx` or `tx`; e.g. `LVDS_25` in HR banks, `LVDS` in HP banks |
| `factor` | 8 | serialisation. 7 series DDR: 4, 6, 8, 10, 14. UltraScale DDR: 4, 8 |
| `rate` | `ddr` | or `sdr` |
| `diff` | true | false for single-ended lanes |
| `diff_term` | false | internal termination on receivers; needs the nominal VCCO |
| `clock` | true | forwarded clock with the data |
| `clocking` | `bufio` | receivers: `bufio` keeps clock and data in one bank, `mmcm` lets data sit elsewhere (by lock or hand edit; the planner still uses one bank) |
| `bank` | any | |

Ports: `<name>_clk_p/n`, `<name>_p[i]`, `<name>_n[i]`. Single-ended: `<name>_clk`, `<name>[i]`.

## gpio

`std`, `dir` (`in`, `out` or `inout`, the default) and `banks` apply to the block. Differential standards need `diff: true`. `signals` maps a port name to a count, or to any of
`count`, `dir`, `std`, `clock`, `diff`, `diff_term`:

```yaml
signals:
  led: {count: 4, dir: out}
  clk100: {clock: true}              # clock-capable ball, P side
  sync: {diff: true, std: LVDS_25, dir: in}
  spare: 8
```

## qspi

No options. Reserves D00 to D03, FCS_B, CCLK and PUDC_B on 7 series. UltraScale uses dedicated bank 0 pins.
