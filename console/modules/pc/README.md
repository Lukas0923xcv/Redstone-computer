# Program counter

`pc.schem` is the module at rest with PC = 0. Its box is 42 x 4 x 28 (x, y, z), 1,407 blocks; the limit is 48 x 16 x 40. The interface is unchanged.

```shell
python -m console.modules.pc.generate    # writes pc.schem
python -m console.modules.pc.measure     # measures the delays, writes delays.json
pytest -n 4 tests/test_console_pc.py
```

There is no adder. Counting up inverts a bit only when all lower bits are 1, so the module offers every bit its inverse and keeps the latches of the other bits locked. The docstring of `generate.py` has the circuit.

| From | To | Measured rt | Budget rt |
|---|---|---|---|
| P3 rises | PC stable | 6 | 6 |
| I, Z, C, KP, KI | setup before P1 rises | 7 | 14 |
| PC stable | setup before P1 rises | 0 | 24 |
| P1 falls | inputs may change | 1 | 5 |
| RST = 1 | PC = 0 | 15 | 24 |
| P1 rises | P3 may rise | 4 | none, the clock leaves 25 |

The setup and hold values are the smallest ones at which a test program still runs without a mistake, with P1 exactly 5 rt wide. They use the whole width of P1, so a shorter P1 needs more setup. The PC may change right up to P1 because P1 itself takes several rt to reach the latches.

Block changes per instruction: 613 when counting, 1,353 in a random mix with 70 % branches and random flags and keys. The 6 bit counter of the first computer needs 1,490 when counting.

For the integration:

- North face, x of each port: I15 4, KP 8, KI1 10, I8 14, KI0 18, I14 20, I13 24, I12 28, C 30, Z 34, and I6..I0 at 2, 6, 12, 16, 22, 26, 32.
- South face: PC6..PC0 at 2, 6, 12, 16, 22, 26, 32, then P3 28, P1 36, RST 38.
- I8 must be 0 in BZ, BC and BN. The assembler always writes it so. With I8 = 1 and no key pending these would not branch, unlike in the emulator.
- HLT needs a clock that gives no P1, as specified. With a P1 the module would treat HLT like BZ.
- The PC output is 0 from 15 rt after RST rises, and the inputs may do anything while RST = 1.

To check in vanilla 26.3: everything here ran in MCHPRS only. The part that most deserves a look is the carry lane at y = 3, z = 21. It climbs over seven glass blocks and relies on dust passing a signal up over glass and not down.
