# Clock of the game computer

`python -m console.modules.clock.generate` writes `clock.schem`. `python -m console.modules.clock.bench` measures and writes `delays.json`. Tests: `pytest -n 4 tests/test_console_clock.py`, output in `test_output.txt`.

Box 18 x 8 x 14, 756 blocks. The limit is 36 x 24 x 32, the first computer's clock is 29 x 15 x 36 with 1878 blocks.

## Ports

| Port | x | Face | | Port | x | Face |
|---|---|---|---|---|---|---|
| P3 | 2 | north | | P2 | 2 | south |
| LONG | 4 | north | | P1 | 6 | south |
| RESET | 10 | north | | HALT | 12 | south |
| RUN | 14 | north | | SHORT | 14 | south |
| START | 16 | north | | RST | 16 | south |

`build()` returns these cells. They change if the placement or the spacing changes, so read them from there.

## Measured in MCHPRS

| Quantity | rt |
|---|---|
| Short, normal, long cycle | 67, 95, 127 |
| P1 to P2, long | 13, 45 |
| P2 to P3 | 12 |
| P3 to P1, short | 70, 42 |
| Width of P1, P2, P3 | 5 |
| HALT, SHORT, LONG stable before the P1 of a short cycle (budget 3) | 3 |
| START to P1 if the first instruction is short, else 28 more | 10 |
| RESET to RST = 1 | 150 |
| RST width for a press of 10 rt | 71 |
| Last P2 to RST = 1, worst case (required 65) | 66 |
| RST = 0 to the first START that counts | 4 |
| Block changes per short, normal, long cycle | 542, 626, 693 |
| Most switch-offs of one torch in 30 rt (limit 8) | 1 |

## How it works

The pulse passes the stop gate and the HALT and SHORT gate at one point, 42 rt after P3. A short instruction gives P1 there. Any other goes through 28 rt more. LONG splits the way from P1 to P2 in the same manner. The gates are comparators in subtract mode with one side input per condition. A pulse stopped by HALT or RESET is gone.

RUN is a repeater locked from the side, which samples NOT (HALT or STOP) while a pulse is at the gate. START makes one pulse if RUN is 0.

The reset has no latch. RESET is widened from 10 to 71 rt, runs through one long delay line and comes out as RST. STOP is the OR of taps of that line, so it covers everything from RESET until 8 rt after RST. The stop gate reads STOP through a repeater that is locked while a pulse passes. A RESET therefore lets the whole pulse through or none of it.

## What an integrator should know

- RUN falls when the stopped pulse reaches the gate, up to one cycle after RESET. The instruction that was running is completed first.
- P1 can come 14 rt after RST falls, if START is pressed 4 rt after that. If the modules need longer to leave the reset, raise `tail` in `parts.reset`.
- START after HLT does nothing until RESET. RUN stays 0.
- A START button that is held down through the end of a reset counts only after it has been released for 5 rt.

## Spacing

`build(spacing=...)` takes any of the five values in `generate.SPACING`. Every combination in these ranges works:

| Value | Range |
|---|---|
| P1-P2 | 6 to 21 |
| P1-P2 long | P1-P2 plus 13 to 52 |
| P2-P3 | 5 to 20 |
| P3-P1 short | 22 to 73 |
| P3-P1 | P3-P1 short plus 14 to 53 |

The three boxes in `placement.py` differ in the length of their delay lines, and `build` takes the smallest one that fits. The default sits at the upper end of the small box for P1-P2 (at most 13) and P2-P3 (at most 12). One rt more needs the second box, 18 x 8 x 16. The third is 20 x 8 x 16. Outside the ranges some combinations still work, and the others raise an error.

## Placement

`parts.py` draws the pieces. `search/run.py` finds their places and the wires by simulated annealing and writes `placement.py`. `layout.py` checks every contact between nets and the signal level at the end of every wire each time the module is built. Searches of 4 to 12 minutes each for 16 x 8 x 14, 16 x 8 x 13, 18 x 8 x 13 and 18 x 8 x 12 found nothing. The closest one, 16 x 8 x 14, missed one wire level.

## Not checked

- MCHPRS uses the rules of 1.21.8, the target is 26.3. Nothing here was tried in the real game.
- The simulator works in whole redstone ticks. Buttons pressed on odd game ticks were not simulated.
