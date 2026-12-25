# ALU and flags

`python -m modules.alu.generate` writes `alu.schem`. Tests are in `tests/test_alu.py`, their output is in `test_report.txt`.

The build occupies x 1 to 95, y 0 to 21 and z 0 to 55 of the 96x48x56 box (14,683 blocks). Ports, polarity and meaning follow ARCHITECTURE.md without changes. The schematic's position (0, 0, 0) is the module's minimum corner.

## How it works

`cascade.py` stacks eleven planes of parallel dust lines, each line the NAND of lines in the plane above. Operands climb a glass ladder behind the ports and the result comes out at the bottom.

Each bit has a 12-wide slice that computes `u`, the result without a carry, and the carry terms `g` and `t`. ADD uses g = a AND b, t = a OR b. SUB replaces a with NOT a in both, which turns the carry into a borrow. For the other operations every g is 0. The carries come from a full lookahead in two planes, so carry delay does not grow by a gate per bit. The result is u XOR k, and k is 0 for the logic operations.

C is k8 for ADD, NOT k8 for SUB and a0 for SHR. NOT ZERO is the OR of the result bits. Both flags pass a capture latch (P1) and a flag latch (P2 AND any operation) made of locked repeaters. RST opens the flag latch and forces its input to 0.

## Delays

In rt, from the cell in front of the input port. The measured value is the worst one seen in the simulator. The longest path is counted over all repeaters and torches, including paths no input may be able to use.

| From | To | Measured | Longest path | Budget |
|---|---|---|---|---|
| A, B, operation | D | 26 | 26 | 48 |
| A, B, operation | flag capture latch | 28 | 29 | 54 |
| P1 falling | flag capture latch closed | 4 | | 6 |
| P2 falling | flag latch closed | 5 | | 6 |
| P2 rising | Z, C | 7 | | 8 |
| RST rising | Z = C = 0 | 8 | | 24 |

The capture latch numbers include the 1 rt of the latch repeater.

## Tests

Each operation runs all pairs of 11 edge values plus 1,000 random operand pairs. ADD and SUB also get 72 cases each that start a carry in one bit and stop it in another. Mixed operations run in both engines, four rotations and three positions. One test drives P1, P2 and the operands exactly at the budget limits.

On 25.12.2026 I removed each of the 656 torches in turn and ran the settled test: 655 removals made it fail. The remaining torch, (53, 2, 12), locks the capture latch and only matters when operands move after P1. A separate test covers it. An earlier run of this check exposed redundant torches in the carry logic, which are gone.

All tests ran in MCHPRS with 1.21.8 rules, none in Minecraft itself. No torch switched off 8 times within 30 rt.
