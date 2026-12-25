# Register file

r0 = 0, r1 to r7 with 8 bits, read ports A and B, one write port, write latch W. 56 x 11 x 48 blocks, minimum corner (0, 0, 0), 9,450 blocks. The first computer's register file is 75 x 18 x 56 with 12,224 blocks.

```shell
python -m console.modules.regfile.generate     # regfile.schem, at rest with all registers 0
python -m console.modules.regfile.measure      # delays.json
python -m pytest tests/test_console_regfile.py -n 4
```

## Layout

The registers exist twice, one copy above the other, because each read port needs its own. From north to south: write latch and choice of M or W (`north.py`), the cells with the address decoders on top (`array.py`), the ends of the address lines and the ports (`south.py`). The wires between the ports and the address lines were found by a random search and are stored as coordinates in `wires.py`.

A bit is one locked repeater that holds the inverted value. Only the upper copy decodes the write address, the lower copy gets its write lines from it.

## Ports

All at y = 1. North face, z = 0:

| x | 2 | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 18 | 20 |
|---|---|---|---|---|---|---|---|---|---|---|
| port | D0 | W0 | M0 | D1 | W1 | M1 | D2 | W2 | M2 | D3 |
| x | 22 | 24 | 26 | 28 | 30 | 32 | 34 | 36 | 38 | 40 |
| port | W3 | M3 | P1 | RST | D4 | W4 | M4 | D5 | W5 | M5 |
| x | 42 | 44 | 46 | 48 | 50 | 52 | 54 |
| port | D6 | W6 | M6 | D7 | W7 | M7 | MRE |

South face, z = 47:

| x | 0 | 2 | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 18 |
|---|---|---|---|---|---|---|---|---|---|---|
| port | INH | RWE | B0 | B1 | A0 | P2 | B2 | A1 | RD2 | B3 |
| x | 20 | 22 | 24 | 26 | 28 | 30 | 32 | 34 | 36 | 38 |
| port | A2 | RD1 | RD0 | A3 | RA0 | RB0 | RB1 | B4 | A4 | RA1 |
| x | 40 | 42 | 44 | 46 | 48 | 50 | 52 | 54 |
| port | B5 | A5 | RA2 | B6 | A6 | RB2 | B7 | A7 |

## Measured

In redstone ticks, port repeaters included, the same in MCHPRS's reference engine and in Redpiler. Not tried in the real game.

| from | to | measured | budget |
|---|---|---|---|
| RA, RB | A, B | 13 | 14 |
| P1 | W | 6 | 6 |
| D | W latch | 0 | 2 |
| P1 | W latch closed | 4 | 5 |
| M, MRE, W | registers | 5 | 8 |
| RD, RWE, INH | registers | 1 | 8 |
| P2 | registers closed | 11 | 11 |
| P2 | A, B | 17 | 18 |
| RST | A, B | 28 | 40 |

P1 to W and P2 to closed registers have no reserve. RD, RWE and INH may change 2 rt after P2 falls; how early M may change was not measured, so hold it for the full 11.

Block changes per instruction with random registers and data: 5,100. The first computer's register file needs 7,200 for the same operations.
