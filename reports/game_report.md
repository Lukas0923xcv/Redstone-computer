# Test report of the game computer, 25.12.2026

Everything ran in the MCHPRS redstone engine (commit 3c93c33, Minecraft 1.21.8 rules), in its reference engine and in the faster Redpiler. **None of this proves that the build works in vanilla Minecraft.** Nobody has run it there yet. Every test name with its result is in [game_tests.txt](game_tests.txt).

## Complete computer

Before every instruction the test compares the signals at the modules' inputs and all 768 lamps of the screen with the Python emulator. A register error shows when a later instruction reads the register.

| Test | Result |
|---|---|
| Pong, three games of up to 2,500 instructions with players of different skill who press keys | match |
| Breakout, 2,000 instructions with a player | match |
| 8 random programs, 500 instructions each, with random key presses | match |
| 4 random programs in the reference engine, 60 instructions each | match, most switch-offs of one torch in 30 rt: below 8 |
| Random programs in 4 rotations at 4 positions, 40 instructions each | match |
| RESET at 24 random moments, then the program again | screen dark, starts over correctly |
| START in the first ticks after a reset, and START after HLT and RESET | match |
| One dust under the modules removed, three times | noticed every time |

Integration, wiring, panel and emulator tests: 90 passed. Module tests: 677 of 679 passed in the full run. The two failures and what I did:

- The ROM's schematic still held an older Pong. I generated it again and the test passes.
- One control test removes every part of the clock in turn and expects a failure each time. At the new clock speed, one repeater can be missing without any check failing: a RESET that arrives at the same moment as the pulse then stops it one instruction earlier, which is allowed. The test now names this part as an exception.

The first computer still works with the changed tools: its integration and simulator tests pass (53 in the integration files, 28 simulator tests).

## What went wrong on the way

- ST wrote to the wrong address when the joined computer first ran it. My design sent the address through the adder together with the data. The address is now ra div 2, which goes through the shifter. Control was changed for it.
- The first version changed 60,000 blocks per instruction in Pong's ball loop, more than the first computer. Unused instruction bits now copy the instruction before, the loop stands at address 34, and the adder stays on during BN: 39,000.

## What you have to check in vanilla 26.3

1. After pasting nothing moves and the screen is dark. If parts flicker, pasting caused block updates.
2. START: the lamp between the buttons lights up. Pong's side walls appear first, line by line from the top, then the bars at the top and bottom, the paddles and the ball.
3. The ball moves diagonally, one pixel per step, and leaves no trail. It bounces off walls and paddles.
4. Every key moves its paddle once per press, up to the wall.
5. All three lamps of a pixel light together, and no neighbour lights with them.
6. RESET in the middle of a game darkens the screen, START begins again. A player can press a button on a half redstone tick, which the simulator can't do.
7. The program counter relies on dust that passes a signal up over glass and not down. The simulator does that, please report if the computer runs in the wrong order.
8. How high `/tick rate` can go before `/tick query` shows that the server falls behind.

If something is wrong, a screenshot of the screen and the number of the step above help most.
