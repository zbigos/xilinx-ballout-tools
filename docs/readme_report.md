# Camera to PCIe bridge on an XC7A100T

Part xc7a100tfgg484. Top view, row A at the top, column 1 on the left. 0 error(s), 0 warning(s).

## Banks

| Bank | Type | Side | VCCO | Used by | Usable balls left |
|---|---|---|---|---|---|
| 13 | HR | bottom | 2.5 V | link (18) | 16 |
| 14 | HR | right | 3.3 V | board (7), qspi (6) | 5 |
| 15 | HR | right | 2.5 V | - | 31 |
| 16 | HR | top | 2.5 V | cam (10) | 38 |
| 34 | HR | bottom | 1.35 V | ddr3 (22) | 26 |
| 35 | HR | left | 1.35 V | ddr3 (30) | 18 |

## ddr3 (dram)

Banks 34, 35; left edge, mean depth 2.7 balls (deepest 6).

| Group | Signal | Ball | Bank | Function |
|---|---|---|---|---|
| ddr3 byte 0 | ddr3_dqs_p[0] | R3 | 34 | IO_L3P_T0_DQS_34 |
| ddr3 byte 0 | ddr3_dqs_n[0] | R2 | 34 | IO_L3N_T0_DQS_34 |
| ddr3 byte 0 | ddr3_dq[0] | T1 | 34 | IO_L1P_T0_34 |
| ddr3 byte 0 | ddr3_dq[1] | U1 | 34 | IO_L1N_T0_34 |
| ddr3 byte 0 | ddr3_dq[2] | U2 | 34 | IO_L2P_T0_34 |
| ddr3 byte 0 | ddr3_dq[3] | V2 | 34 | IO_L2N_T0_34 |
| ddr3 byte 0 | ddr3_dq[4] | W1 | 34 | IO_L5P_T0_34 |
| ddr3 byte 0 | ddr3_dq[5] | W2 | 34 | IO_L4P_T0_34 |
| ddr3 byte 0 | ddr3_dq[6] | Y1 | 34 | IO_L5N_T0_34 |
| ddr3 byte 0 | ddr3_dq[7] | Y2 | 34 | IO_L4N_T0_34 |
| ddr3 byte 0 | ddr3_dm[0] | U3 | 34 | IO_L6P_T0_34 |
| ddr3 byte 1 | ddr3_dqs_p[1] | Y3 | 34 | IO_L9P_T1_DQS_34 |
| ddr3 byte 1 | ddr3_dqs_n[1] | AA3 | 34 | IO_L9N_T1_DQS_34 |
| ddr3 byte 1 | ddr3_dq[8] | V4 | 34 | IO_L12P_T1_MRCC_34 |
| ddr3 byte 1 | ddr3_dq[9] | W4 | 34 | IO_L12N_T1_MRCC_34 |
| ddr3 byte 1 | ddr3_dq[10] | Y4 | 34 | IO_L11P_T1_SRCC_34 |
| ddr3 byte 1 | ddr3_dq[11] | AA1 | 34 | IO_L7P_T1_34 |
| ddr3 byte 1 | ddr3_dq[12] | AA4 | 34 | IO_L11N_T1_SRCC_34 |
| ddr3 byte 1 | ddr3_dq[13] | AB1 | 34 | IO_L7N_T1_34 |
| ddr3 byte 1 | ddr3_dq[14] | AB2 | 34 | IO_L8N_T1_34 |
| ddr3 byte 1 | ddr3_dq[15] | AB3 | 34 | IO_L8P_T1_34 |
| ddr3 byte 1 | ddr3_dm[1] | AB5 | 34 | IO_L10N_T1_34 |
| ddr3 addr/cmd | ddr3_ck_p[0] | K1 | 35 | IO_L7P_T1_AD6P_35 |
| ddr3 addr/cmd | ddr3_ck_n[0] | J1 | 35 | IO_L7N_T1_AD6N_35 |
| ddr3 addr/cmd | ddr3_addr[0] | M1 | 35 | IO_L15P_T2_DQS_35 |
| ddr3 addr/cmd | ddr3_addr[1] | L1 | 35 | IO_L15N_T2_DQS_35 |
| ddr3 addr/cmd | ddr3_addr[2] | M2 | 35 | IO_L16N_T2_35 |
| ddr3 addr/cmd | ddr3_addr[3] | K2 | 35 | IO_L9P_T1_DQS_AD7P_35 |
| ddr3 addr/cmd | ddr3_addr[4] | M3 | 35 | IO_L16P_T2_35 |
| ddr3 addr/cmd | ddr3_addr[5] | L3 | 35 | IO_L14P_T2_SRCC_35 |
| ddr3 addr/cmd | ddr3_addr[6] | J2 | 35 | IO_L9N_T1_DQS_AD7N_35 |
| ddr3 addr/cmd | ddr3_addr[7] | K3 | 35 | IO_L14N_T2_SRCC_35 |
| ddr3 addr/cmd | ddr3_addr[8] | L4 | 35 | IO_L18N_T2_35 |
| ddr3 addr/cmd | ddr3_addr[9] | H2 | 35 | IO_L8P_T1_AD14P_35 |
| ddr3 addr/cmd | ddr3_addr[10] | K4 | 35 | IO_L13P_T2_MRCC_35 |
| ddr3 addr/cmd | ddr3_addr[11] | H3 | 35 | IO_L11P_T1_SRCC_35 |
| ddr3 addr/cmd | ddr3_addr[12] | J4 | 35 | IO_L13N_T2_MRCC_35 |
| ddr3 addr/cmd | ddr3_addr[13] | G1 | 35 | IO_L5P_T0_AD13P_35 |
| ddr3 addr/cmd | ddr3_addr[14] | L5 | 35 | IO_L18P_T2_35 |
| ddr3 addr/cmd | ddr3_addr[15] | G2 | 35 | IO_L8N_T1_AD14N_35 |
| ddr3 addr/cmd | ddr3_ba[0] | J5 | 35 | IO_L10P_T1_AD15P_35 |
| ddr3 addr/cmd | ddr3_ba[1] | G3 | 35 | IO_L11N_T1_SRCC_35 |
| ddr3 addr/cmd | ddr3_ba[2] | F1 | 35 | IO_L5N_T0_AD13N_35 |
| ddr3 addr/cmd | ddr3_ras_n | K6 | 35 | IO_L17P_T2_35 |
| ddr3 addr/cmd | ddr3_cas_n | H5 | 35 | IO_L10N_T1_AD15N_35 |
| ddr3 addr/cmd | ddr3_we_n | F3 | 35 | IO_L6P_T0_35 |
| ddr3 addr/cmd | ddr3_cs_n[0] | J6 | 35 | IO_L17N_T2_35 |
| ddr3 addr/cmd | ddr3_odt[0] | E1 | 35 | IO_L3P_T0_DQS_AD5P_35 |
| ddr3 addr/cmd | ddr3_cke[0] | E2 | 35 | IO_L4P_T0_35 |
| ddr3 addr/cmd | ddr3_reset_n | D1 | 35 | IO_L3N_T0_DQS_AD5N_35 |
| ddr3 sys_clk in | ddr3_sys_clk_p | H4 | 35 | IO_L12P_T1_MRCC_35 |
| ddr3 sys_clk in | ddr3_sys_clk_n | G4 | 35 | IO_L12N_T1_MRCC_35 |

## pcie (gt)

Banks 216; top edge, mean depth 2.8 balls (deepest 6).

| Group | Signal | Ball | Bank | Function |
|---|---|---|---|---|
| pcie | pcie_txp[0] | D7 | 216 | MGTPTXP3_216 |
| pcie | pcie_txn[0] | C7 | 216 | MGTPTXN3_216 |
| pcie | pcie_rxp[0] | D9 | 216 | MGTPRXP3_216 |
| pcie | pcie_rxn[0] | C9 | 216 | MGTPRXN3_216 |
| pcie | pcie_txp[1] | B6 | 216 | MGTPTXP2_216 |
| pcie | pcie_txn[1] | A6 | 216 | MGTPTXN2_216 |
| pcie | pcie_rxp[1] | B10 | 216 | MGTPRXP2_216 |
| pcie | pcie_rxn[1] | A10 | 216 | MGTPRXN2_216 |
| pcie | pcie_txp[2] | D5 | 216 | MGTPTXP1_216 |
| pcie | pcie_txn[2] | C5 | 216 | MGTPTXN1_216 |
| pcie | pcie_rxp[2] | D11 | 216 | MGTPRXP1_216 |
| pcie | pcie_rxn[2] | C11 | 216 | MGTPRXN1_216 |
| pcie | pcie_txp[3] | B4 | 216 | MGTPTXP0_216 |
| pcie | pcie_txn[3] | A4 | 216 | MGTPTXN0_216 |
| pcie | pcie_rxp[3] | B8 | 216 | MGTPRXP0_216 |
| pcie | pcie_rxn[3] | A8 | 216 | MGTPRXN0_216 |
| pcie | pcie_refclk_p | F10 | 216 | MGTREFCLK1P_216 |
| pcie | pcie_refclk_n | E10 | 216 | MGTREFCLK1N_216 |

## cam (ioserdes)

Banks 16; top edge, mean depth 1.9 balls (deepest 3).

| Group | Signal | Ball | Bank | Function |
|---|---|---|---|---|
| cam | cam_clk_p | C18 | 16 | IO_L13P_T2_MRCC_16 |
| cam | cam_clk_n | C19 | 16 | IO_L13N_T2_MRCC_16 |
| cam | cam_p[0] | B20 | 16 | IO_L16P_T2_16 |
| cam | cam_n[0] | A20 | 16 | IO_L16N_T2_16 |
| cam | cam_p[1] | A18 | 16 | IO_L17P_T2_16 |
| cam | cam_n[1] | A19 | 16 | IO_L17N_T2_16 |
| cam | cam_p[2] | B21 | 16 | IO_L21P_T3_DQS_16 |
| cam | cam_n[2] | A21 | 16 | IO_L21N_T3_DQS_16 |
| cam | cam_p[3] | C22 | 16 | IO_L20P_T3_16 |
| cam | cam_n[3] | B22 | 16 | IO_L20N_T3_16 |

## link (ioserdes)

Banks 13; bottom edge, mean depth 1.8 balls (deepest 3).

| Group | Signal | Ball | Bank | Function |
|---|---|---|---|---|
| link | link_clk_p | AB16 | 13 | IO_L2P_T0_13 |
| link | link_clk_n | AB17 | 13 | IO_L2N_T0_13 |
| link | link_p[0] | AA9 | 13 | IO_L8P_T1_13 |
| link | link_n[0] | AB10 | 13 | IO_L8N_T1_13 |
| link | link_p[1] | AA10 | 13 | IO_L9P_T1_DQS_13 |
| link | link_n[1] | AA11 | 13 | IO_L9N_T1_DQS_13 |
| link | link_p[2] | AB11 | 13 | IO_L7P_T1_13 |
| link | link_n[2] | AB12 | 13 | IO_L7N_T1_13 |
| link | link_p[3] | Y11 | 13 | IO_L11P_T1_SRCC_13 |
| link | link_n[3] | Y12 | 13 | IO_L11N_T1_SRCC_13 |
| link | link_p[4] | AA13 | 13 | IO_L3P_T0_DQS_13 |
| link | link_n[4] | AB13 | 13 | IO_L3N_T0_DQS_13 |
| link | link_p[5] | Y13 | 13 | IO_L5P_T0_13 |
| link | link_n[5] | AA14 | 13 | IO_L5N_T0_13 |
| link | link_p[6] | AA15 | 13 | IO_L4P_T0_13 |
| link | link_n[6] | AB15 | 13 | IO_L4N_T0_13 |
| link | link_p[7] | Y16 | 13 | IO_L1P_T0_13 |
| link | link_n[7] | AA16 | 13 | IO_L1N_T0_13 |

## qspi (qspi)

Banks 14; right edge, mean depth 3.1 balls (deepest 11).

| Group | Signal | Ball | Bank | Function |
|---|---|---|---|---|
| qspi | qspi_dq[0] | P22 | 14 | IO_L1P_T0_D00_MOSI_14 |
| qspi | qspi_dq[1] | R22 | 14 | IO_L1N_T0_D01_DIN_14 |
| qspi | qspi_dq[2] | P21 | 14 | IO_L2P_T0_D02_14 |
| qspi | qspi_dq[3] | R21 | 14 | IO_L2N_T0_D03_14 |
| qspi | qspi_cs_n | T19 | 14 | IO_L6P_T0_FCS_B_14 |
| qspi | qspi_cclk | L12 | 0 | CCLK_0 |
| qspi | qspi_pudc_b | U22 | 14 | IO_L3P_T0_DQS_PUDC_B_14 |

## board (gpio)

Banks 14; right edge, mean depth 4.1 balls (deepest 8).

| Group | Signal | Ball | Bank | Function |
|---|---|---|---|---|
| board | clk100 | W19 | 14 | IO_L12P_T1_MRCC_14 |
| board | led[0] | Y21 | 14 | IO_L9P_T1_DQS_14 |
| board | led[1] | P20 | 14 | IO_0_14 |
| board | led[2] | N17 | 14 | IO_L21P_T3_DQS_14 |
| board | led[3] | N15 | 14 | IO_25_14 |
| board | sync_p | U20 | 14 | IO_L11P_T1_SRCC_14 |
| board | sync_n | V20 | 14 | IO_L11N_T1_SRCC_14 |
