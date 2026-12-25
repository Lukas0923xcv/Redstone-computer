# Test report, 25.12.2026

`pytest -n 4 tests`: **562 passed, 4 skipped** in 10 min 6 s. The skipped cases would need a HALT before START. Every test name with its result is in [final_tests.txt](final_tests.txt).

Everything ran in the MCHPRS redstone engine (commit 3c93c33, Minecraft 1.21.8 rules), driven by scripts through `sim/`. MCHPRS has two engines: the reference engine, which updates blocks one by one, and the faster Redpiler. I also compared the redstone rules MCHPRS uses with the code of the 26.3 server by reading it, and found no difference. **None of this proves that the computer works in vanilla Minecraft.** Nobody has run it there yet.

## Complete computer

Before every instruction the test compares the PC, all wires between modules, all registers in both copies, all 32 RAM bytes, both flags and the lamps of the display with the Python emulator.

| Test | Result |
|---|---|
| Fibonacci, both engines | 79 instructions, lamps end at 233, all 14 values in order |
| Multiplication by repeated addition, 9 operand pairs including 0, 200 * 3 = 88 modulo 256 and 60 rounds of the loop | correct |
| RAM test, both engines: write all 32 bytes, read them back | 453 instructions, lamps show 32 |
| Fibonacci in 4 rotations at 4 positions, both engines | 233 every time |
| RESET at 52 moments spread over an instruction, then START | the instruction completes or never starts, RAM is never damaged |
| START at the first moment it counts after RESET, and START while running | as expected |
| RAM test, RESET, new ROM pasted over the old one, multiplication | 42 for 6 * 7 |
| 4 random programs with the clock at its calculated limit of 131 rt | match, so the shipped 150 rt has reserve |
| Joining the modules one at a time, 3 random programs per stage | match |
| Most switch-offs of one torch in 30 rt, vanilla burns out at 8 | 3 (Fibonacci) |

As a control, I removed 6 random ALU torches one at a time. The RAM test noticed 4 of them. The other two carry cases that this program never computes, which the ALU's own tests cover.

## Modules

| Module | What its tests cover |
|---|---|
| ALU | per operation 121 edge pairs plus 1,000 random pairs, 72 extra carry cases each for ADD and SUB, result, Z and C |
| Registers | every register with every value from 0 to 255, all 64 combinations of read ports, reset during a write |
| RAM | march test over every address and bit, random traffic, no write without P2 and MWE |
| ROM | every address, all 4,032 address changes with six contents |
| Program counter | every address, every jump target with every condition |
| Decoder | every input state, every change of opcode |
| Display | all 256 values, all 65,280 changes of value |
| Clock | START and RESET at every tick of a cycle, reset length, other clock speeds |

Each module also runs at several positions and in four rotations, and has a control test that removes parts and must fail.

## What went wrong on the way

- The register file's schematic first shipped with random contents. Its generator now exports it at rest with zeros.
- When I shortened the clock, the comparison reported a wrong D bus at 100 rt between P3 and P1. The circuit was right: the test read D before it was due. With that fixed, the first real error appears at 88 rt. The calculated limit is 95 rt without slack, and the clock uses 106.

## What you have to check in vanilla 26.3

In this order, because each step needs the one before:

1. After pasting, nothing moves and the display shows 0. If parts flicker, pasting caused block updates.
2. START: the lamp above the button lights up, and the display shows 1 after about 2 minutes, 2 after 5 and 3 after 7 (at 20 TPS).
3. Fibonacci ends at 233 and the START lamp goes out.
4. All lamps of a segment light together. One repeater powers the middle lamp, which has to light its two neighbours.
5. RESET sets the display to 0, and START runs the program again. Try RESET in the middle of a run too, because a player can press a button on a half redstone tick, which the simulator can't do.
6. With `roms/multiply.schem` the display ends at 143, with `roms/ram_test.schem` at 32. Pasting a ROM over the old one is untested in the game.
7. Chunk borders and leaving the area: stay close for the first run, then try it from further away with `/forceload` active.

If a result is wrong, note the program, the display value and how long it had been running. The emulator's `--trace` then shows which instruction was due.
