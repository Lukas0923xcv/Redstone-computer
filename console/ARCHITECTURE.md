# Game computer: architecture

Version 2 of the redstone computer, for games. The first computer in `rsc/` and `modules/` stays as it is; this one reuses its tools (`rsc.blocks`, `rsc.sim`, `rsc.pla`, `modules/alu/cascade.py`).

What changed and why:

- The decimal display is replaced by a screen of 16 x 16 lamps. The 32 bytes of RAM are the screen, so a program draws with ST, reads the picture with LD, and no block is spent on a second memory.
- One instruction, `MOVE`, moves a pixel, reports in C if the target was lit, and does nothing in that case. A second one, `BN`, loops while there is neither a hit nor a key press. Pong's ball needs two instructions per step.
- Speed is limited by the server's work as well as by ticks: the first computer changes 32,600 blocks per instruction. Short lines and few switching lines matter as much as few gates.
- Three cycle lengths instead of one. Branches and LDI skip the ALU time, memory and pixel instructions get extra time.
- Wires run underneath the modules, in a slab of four layers. There is no wiring channel.

Rules from the first computer still hold: Python generates every block, vanilla redstone only, no quasi-connectivity, no dependence on update order, direction or position, tests in MCHPRS (reference engine and Redpiler), no claim without test output. 1 rt = 1 redstone tick = 2 game ticks.

## Instructions

`console/isa.py` has the encoding, `console/emulator.py` the exact meaning. 8 registers of 8 bits (r0 = 0), 128 instructions of 16 bits, 4 keys.

| Opcode | Name | Effect | Cycle |
|---|---|---|---|
| 0 | NOP | nothing | short |
| 1..6 | ADD SUB AND OR XOR SHR rd, ra, rb | as before, set Z and C | normal |
| 7 | LDI rd, imm8 | rd = imm8 | short |
| 8 | LD rd, [ra] | rd = RAM[(ra >> 1) mod 32] | long |
| 8, bit 0 = 1 | IN rd | rd = pending keys in bits 0..3, then none is pending | short |
| 9 | ST [ra], rb | RAM[(ra >> 1) mod 32] = rb | long |
| 10, bits 1..0 = 0 | TEST ra, rb | p = ra + rb; C = pixel p | long |
| 10, 1 | PLOT ra, rb | same, and pixel p = 1 | long |
| 10, 2 | ERASE ra, rb | same, and pixel p = 0 | long |
| 10, 3 | MOVE rd, ra, rb | C = pixel p; if it was 0: pixel p = 1, pixel ra = 0, rd = p | long |
| 11 | JMP a | PC = a, 7 bits | short |
| 11, bit 8 = 1 | JK a | if a key is pending: PC = a + 8 * (lowest pending key), and that key is cleared | short |
| 12, 13 | BZ a, BC a | branch if Z, if C | short |
| 14 | HLT | stop | short |
| 15 | BN a | branch if C = 0 and no key is pending | short |

Pixel p = 16 * y + x, from the top left. It is bit p mod 8 of byte p div 8. Pixel instructions also set Z if p = 0. In all pixel instructions other than MOVE, rd is 0 in the instruction word.

An address of LD and ST counts in steps of 4 pixels: 4 * y + x div 4, bit 0 is ignored. So byte n has the addresses 2n and 2n + 1.

JK adds by OR: bits 3 and 4 of `a` must be 0, which the assembler checks.

## One instruction

Storage is a repeater locked from the side, open while its strobe is 1. The strobes are 5 rt wide.

1. P3 loads the PC. ROM, decoder, register read and ALU settle. D = result.
2. P1 captures: D into the W latch, flags, next PC, and in the screen the old position A.
3. For LD, ST and pixel instructions the clock now waits. W is the address. The screen reads it: M = loaded byte, HIT = pixel at W, INH = 1 if MOVE is blocked.
4. P2 commits: register (from W, or from M for LD), flags, C from HIT, row W of the screen, key latches.
5. P3 comes soon after P2, before the old values matter: the new instruction reaches the modules at least 13 rt after P3 rises.
6. After the P2 of a MOVE that was not blocked, the screen clears the old pixel by itself, while the next instruction runs.

Spacing, from measured delays and the wires (`python -m console.timing`): P1-P2 10 rt (long: 43), P2-P3 8, P3-P1 68 (short: 51). That gives short 69, normal 86, long 119 rt. The first computer needs 150.

## Module contract

`console/arch.py` lists ports, box limits and delay budgets. Folder: `console/modules/<name>/` with `generate.py`, `<name>.schem`, `delays.json` (measured, same keys as the arcs), `test_output.txt` and a short `README.md`; tests in `tests/test_console_<name>.py`.

- `build()` returns (grid, inputs, outputs), ports as {name: (cell, travel direction)}, like the first computer's generators.
- **You choose where each port sits**: any of the four faces of your box, y = 1, even x (even z on the east and west face), 2 apart or more, one repeater with delay 1, pointing in or out. Order and face are free, so take what makes the module small. The wiring generator reads the positions.
- Outer rows (first and last x and z) hold only ports and inert blocks. Floor y = 0. Nothing below, nothing in front of the ports.
- Active high. An output repeater gives 15 in front of it. An input gets at least level 1 in front of its repeater.
- D is a shared bus: every driver gives 0 when not selected.
- `console.check.check_interface(name, grid, inputs, outputs)` must pass.
- Box limits are upper limits. Aim, in this order: delays within budget, small box volume, few block changes per instruction (`Sim.activity()`), few blocks.
- No torch may switch off 8 times within 30 rt (`Sim.burnout()`).
- Test all inputs or all states where that is possible, else edge cases plus at least 1,000 random ones, in both engines, in four rotations and at several positions. Setup and hold limits get a test that uses exactly the budget. Removing parts must make a test fail.
- Deliver the schematic at rest, all storage 0. `modules/regfile/generate.py` (`at_rest`) shows a trap there.

## Modules

**clock**: START and RESET are pulses of 10 rt or longer from buttons on the panel. RUN = 1 from START to HLT or RESET (drives a lamp). As in the first computer: one pulse circulates, START is ignored while running or resetting, a RESET at any moment lets the started instruction finish or does not start it, then RST is 1 for at least 70 rt. HALT stops before P1. New: SHORT = 1 sends the pulse back early, LONG = 1 delays P2 against P1. HALT, SHORT and LONG are stable 3 rt before the P1 of a short cycle and stay so until after P3. `build(spacing=...)` takes the five spacings; every combination must work. A MOVE's second write may need up to 60 rt after P2, so RST must rise at least 65 rt after the last P2.

**pc**: 7 bits. TAKE = JMP, or BZ and Z, or BC and C, or BN and not C and not KP, or JK and KP. For JK, bits 3 and 4 of the target are I3 or KI0, I4 or KI1. It decodes the opcode I12..15 and I8 itself.

**rom**: 128 words. `build(words)`, and a command that writes a ROM schematic from a program. Only torches may depend on the program.

**control**: opcode decoder, immediate, keys.

| Output | 1 for |
|---|---|
| ADD | ADD, TEST, PLOT, ERASE, MOVE, and without effect JMP, JK, HLT, BN |
| CE | ADD only: the carry goes to C |
| SUB AND OR XOR | that instruction |
| SHR | SHR, LD (not IN), ST |
| FE | the six ALU and four pixel instructions: flags change |
| RWE | ALU, pixel, LDI, LD, IN |
| MRE, MWE | LD (not IN), ST |
| PIX, SET, CLR | opcode 10, with bit 0, with bit 1 |
| HALT, SHORT, LONG | HLT; NOP LDI IN JMP JK BZ BC BN HLT; LD ST and opcode 10 |

For LD and ST the address passes the ALU as A >> 1, the only operation that ignores B, which is the byte ST writes. So an address register holds twice the byte number and its lowest bit does not matter. D = immediate for LDI, the pending keys for IN, else 0. KEY0..3 are pulses of 10 rt or longer at any time. Each sets a latch. KP = any pending, KI = number of the lowest pending one. KP, KI and D must only change within 16 rt after P2 rises, never at another time, because the pc latches them. At P2, IN clears all pending keys and JK clears the one KI names; a key pressed at that same moment may be lost. RST clears all.

**regfile**: r1..r7 with two read ports and the W latch, as in the first computer. New: W is an output, the registers take M when MRE = 1 and W otherwise (M is 0 when MRE = 0), and INH = 1 blocks the write.

**alu**: as in the first computer, plus: C = carry of ADD only if CE, FE opens the flag latch at P2, and C is also set if HIT = 1 at P2. HIT is 0 for all but pixel instructions, and changes between P1 and P2.

**screen**: 16 rows of 16 lamps on the south face, ports on the other three faces. The top row is y = 0 of the picture and pixel x = 0 is on the left for a player who stands south of it and looks north (x grows to the east). Lit and dark pixels must be easy to tell apart; one pixel may be several lamps, and pixels must not light their neighbours. Suggested pitch: 3 wide, 2 or 3 high.

- Address from W. ST and LD: row = W4..1, W0 = 1 for the right half. Pixel instructions: row = W7..4, column = W3..0. Bit k of a byte is the k-th pixel from the left.
- At P1, if PIX and CLR and SET: capture A as the old position.
- HIT = PIX and pixel at W. INH = HIT and SET and CLR.
- At P2: ST writes B to 8 pixels. PIX writes one pixel: SET and not HIT gives 1, CLR and not SET gives 0. Otherwise nothing changes.
- After a MOVE that was not blocked, clear the pixel at the captured position, done 60 rt after P2 rises. W and the controls change meanwhile, so capture what you need.
- A useful fact: if a row is written with its own read-back value, a latch that opens changes nothing. So a row can be written as a whole, with only one column replaced on the way, and the array needs one write line and one read line per row.
- RST clears the screen.
- No pixel may flicker that an instruction does not change.
