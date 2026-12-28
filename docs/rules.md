# Rules

What `ballout check` verifies. Document numbers are the AMD guides each rule comes from; read them when a design is
close to a limit.

## Every design

| Rule | Meaning |
|---|---|
| `PORT_MISSING`, `PORT_UNKNOWN` | pinout and spec list different ports |
| `BALL_TWICE`, `BALL_UNKNOWN`, `BALL_AVOIDED`, `LOCK_MOVED` | bookkeeping |
| `NOT_AN_IO` | a user signal on a power, ground, transceiver or dedicated ball |
| `STD_BANK_TYPE` | I/O standard not available in that bank type (UG471, UG571) |
| `VCCO` | standards in one bank need different supplies, or not the one the board provides; or the board feeds an HP bank more than 1.8 V (UG471, UG571) |
| `VREF_USED` | a VREF ball carries a signal in a bank that needs VREF (UG471) |
| `DIFF_PAIR`, `DIFF_POLARITY` | differential signals must sit on a P/N pair, the right way round |
| `CLOCK_PIN`, `CLOCK_N_SIDE` | clock inputs need MRCC/SRCC/GC balls; single-ended clocks use the P side (UG472, UG572) |
| `CONFIG_PIN` | warning: the ball also has a configuration function (UG470, UG570) |

LVDS inputs without internal termination accept any VCCO, as long as the signal stays within the input range: at most
VCCO + 0.2 V on Artix-7 (DS181). In a 1.35 V bank an LVDS oscillator can exceed that. AC-couple and bias it, or check its data
sheet. `ballout` does not check this.

## dram (UG586 for DDR3, PG150 for DDR4)

| Rule | Meaning |
|---|---|
| `DRAM_BYTE_SPLIT` | DQ, DQS and DM of a byte share one byte lane |
| `DRAM_LANE_SHARED` | one byte per lane, and no lane shared between two `dram` blocks |
| `DRAM_DQS_PIN` | DDR3: DQS on the lane's DQS pair |
| `DRAM_LANE_POSITION` | DDR4: DQS on N6/N7, DM on N0, DQ on N2-N5 and N8-N11 |
| `DRAM_ADDR_SPLIT` | address, command and CK in one bank (`reset_n` may leave it) |
| `DRAM_ADDR_IN_DATA_LANE`, `DRAM_ADDR_NO_LANE` | address uses byte lanes without data (DDR4 may borrow N1 and N12) |
| `DRAM_BANKS_NOT_ADJACENT`, `DRAM_TOO_MANY_BANKS` | at most three adjacent banks in one I/O column |
| `DRAM_ADDR_NOT_MIDDLE` | with three banks, address is in the middle one |
| `DRAM_BANK_TYPE` | DDR4 needs HP banks |
| `DRAM_VRP_USED` | the DCI reference ball stays free |
| `DRAM_SYSCLK_COLUMN` | system clock in the interface's I/O column |
| `DRAM_NO_SYSCLK` | warning: no `sys_clk`, and no clock input of a `gpio` block or another `dram` in that column. Lists the free pairs. The clock of an `ioserdes` receiver does not count, because it stops with its sender |

## gt (UG482, UG476, UG576, UG578)

| Rule | Meaning |
|---|---|
| `GT_PIN`, `GT_REFCLK_PIN` | right kind and polarity of ball |
| `GT_LANE_SPLIT` | TX and RX of a lane share one channel |
| `GT_REFCLK_REACH` | reference clock at most 2 quads away (UltraScale) or 1 (GTX/GTH). GTP: same quad, a cautious choice, as larger Artix-7 parts can share more |

## ioserdes (UG471, UG472, UG571)

| Rule | Meaning |
|---|---|
| `IOSERDES_CLOCK_BANK` | with `clocking: bufio`, clock and data share a bank |
| `IOSERDES_CLOCK_FAR`, `IOSERDES_SPREAD` | warnings about skew |
| `IOSERDES_WIDTH` | single-ended lanes above 1:8 also use the SERDES of the partner ball, which must stay free |
| `IOSERDES_HD_BANK` | HD banks have no SERDES |

## qspi (UG470)

`QSPI_PIN`: the flash balls are fixed.

## Not checked

Simultaneous switching noise, line rates and speed grades, pin-to-pin package delay, PCIe hard block location,
native-mode PHY rules (UltraScale), memory controller options that need extra pins (parity, multiple ranks),
DRAM-side swap limits such as DDR4 write CRC.
