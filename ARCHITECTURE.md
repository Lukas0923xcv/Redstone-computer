# Architecture

8-bit single-cycle computer for Minecraft Java 26.3. The tables between `generated` markers come from `rsc/arch.py`, `rsc/isa.py` and measured wire delays. Edit those files and run `python -m rsc.docs`; a test fails if this file is out of date.

Units: 1 redstone tick (rt) = 2 game ticks = 0.1 s. Axes: x east, y up, z south.

## Instruction set

Eight 8-bit registers, r0 always reads 0. ROM has 64 words of 16 bits, RAM has 32 bytes, the PC has 6 bits and wraps from 63 to 0. Two flags, Z and C, change only on the six ALU instructions. Writing to r0 drops the result but still sets the flags, which gives a compare.

<!-- generated:opcodes -->
| Opcode | Name | Operands | Effect | Z | C |
|---|---|---|---|---|---|
| 0000 | NOP | none | nothing | kept | kept |
| 0001 | ADD | rd, ra, rb | rd = ra + rb | result = 0 | carry out |
| 0010 | SUB | rd, ra, rb | rd = ra - rb | result = 0 | 1 if ra >= rb |
| 0011 | AND | rd, ra, rb | rd = ra & rb | result = 0 | 0 |
| 0100 | OR | rd, ra, rb | rd = ra \| rb | result = 0 | 0 |
| 0101 | XOR | rd, ra, rb | rd = ra ^ rb | result = 0 | 0 |
| 0110 | SHR | rd, ra | rd = ra >> 1 | result = 0 | old bit 0 |
| 0111 | LDI | rd, imm8 | rd = imm8 | kept | kept |
| 1000 | LD | rd, [ra] | rd = RAM[ra mod 32] | kept | kept |
| 1001 | ST | [ra], rb | RAM[ra mod 32] = rb | kept | kept |
| 1010 | OUT | ra | display = ra | kept | kept |
| 1011 | JMP | addr6 | PC = addr6 | kept | kept |
| 1100 | BZ | addr6 | PC = addr6 if Z | kept | kept |
| 1101 | BC | addr6 | PC = addr6 if C | kept | kept |
| 1110 | HLT | none | stop, PC stays on HLT | kept | kept |
| 1111 | reserved | none | behaves as NOP | kept | kept |
<!-- end -->

One encoding for every instruction. Unused bits are 0.

| Bits | 15..12 | 11..9 | 8..6 | 5..3 | 2..0 |
|---|---|---|---|---|---|
| Register form | opcode | rd | ra | rb | 0 |
| `LDI` | opcode | rd | bit 8 is 0, imm8 in 7..0 | | |
| `JMP`, `BZ`, `BC` | opcode | 0 | 0 in 8..6, addr6 in 5..0 | | |

`ST [ra], rb` keeps its address in ra and its data in rb. `LD rd, [ra]` keeps its address in ra. RAM addresses always come from a register, so load and store need no adder of their own. The assembler adds `MOV`, `CMP` and `TST` as aliases of `OR` and `SUB`.

There is no add-immediate. It would need a multiplexer in front of ALU input B, in the slowest path of the machine. Loops keep a 1 in a register instead.

RESET clears PC, registers, flags and the display. RAM keeps its contents. HLT stops the clock with the PC on the HLT word; to run again press RESET, then START.

## How one instruction runs

The clock sends one pulse through three phases, and combinational logic settles between P3 and the next P1.

1. P3 loads the PC. ROM, decoder, register read, ALU and RAM read settle.
2. The clock checks HALT. If it is 1 the pulse is dropped and the machine is stopped.
3. P1 captures the result bus in the write-back latch, the new flags in the ALU, and the next PC. These latches then close.
4. P2 writes the register, RAM byte, flags or display.
5. P3 moves the next PC into the PC.

Storage is a repeater locked from the side, which is transparent while unlocked. Each loop (register to ALU to register, PC to PC + 1, flags to branch) therefore passes two latches that are never open together. P2 and P3 are separate because the write enables come from the instruction, and P3 changes the instruction.

P1, P2 and P3 are each 8 rt wide. The table gives the smallest spacing between their rising edges, once with every module using its whole delay budget and once with the delays measured on the finished modules (`rsc/measured.py`), both including 2 rt of slack. The clock uses the third column. `python -m rsc.timing` prints every constraint.

<!-- generated:clocking -->
| Spacing | Full budgets, rt | Measured delays, rt | Used, rt | Limit set by |
|---|---|---|---|---|
| P3-P1 | 135 | 97 | 106 | ALU result into the write-back latch |
| P1-P2 | 16 | 16 | 20 | write-back latch closed before registers open |
| P2-P3 | 27 | 18 | 24 | registers closed before RD moves |
| Full cycle | 178 | 131 | 150 | 15.0 s per instruction at 20 TPS |
<!-- end -->

## Interface rules

These hold for every port of every module.

- Polarity: 1 is powered, all signals are active high.
- A port is one repeater with delay 1 in the outermost row of the module's box, pointing in the signal's direction. Its 1 rt counts towards the module's budget.
- Output strength: the port repeater gives 15 in the wiring cell in front of it.
- Input strength: the wiring gives at least 1 at the cell in front of the repeater. A module must not read analog levels from a port.
- Bit 0 is the least significant bit and has the smallest x.
- Ports sit 2 blocks apart. North-row ports use even x, south-row ports odd x. The wiring depends on that.
- Nothing of a module may lie outside its box, and nothing else in the module may touch the box face towards the channel.
- D is a shared bus: ALU, RAM and decoder must each drive 0 when not selected.
- Delays run from the change in the cell outside the input port to the last change in the cell outside the output port. "Setup" and "closed latch" arcs end inside the module.
- Constraint for torches: no torch may switch off 8 times within 30 rt, because vanilla burns it out. The simulator driver counts this.

Allowed blocks: stone, concrete, glass, redstone lamps, dust, repeaters, comparators, torches, levers and stone buttons. Without pistons, droppers and dispensers there is no quasi-connectivity. Observers are left out too.

## Floor plan

Two rows of modules face one wiring channel. Coordinates are relative to the paste position, and the floor is y = 0.

![Floor plan](reports/floorplan.png)

<!-- generated:floorplan -->
| Module | Row | Size x, y, z | Minimum corner | Maximum corner |
|---|---|---|---|---|
| Clock and reset | north | 32x24x40 | (0, 0, 16) | (31, 23, 55) |
| Program counter and branching | north | 48x32x48 | (34, 0, 8) | (81, 31, 55) |
| Program ROM | north | 72x40x56 | (84, 0, 0) | (155, 39, 55) |
| Instruction decoder and control | north | 72x32x48 | (158, 0, 8) | (229, 31, 55) |
| RAM | north | 96x40x56 | (232, 0, 0) | (327, 39, 55) |
| Decimal display | south | 64x40x56 | (0, 0, 145) | (63, 39, 200) |
| Register file and write-back latch | south | 96x32x56 | (134, 0, 145) | (229, 31, 200) |
| ALU and flags | south | 96x48x56 | (232, 0, 145) | (327, 47, 200) |
| Wiring channel | middle | 328x6x89 | (0, 0, 56) | (327, 5, 144) |

Whole computer: 328x48x201 blocks, 40 wiring tracks.
<!-- end -->

START, RESET and the display are on the west face, x = 0. That side is where the player stands.

The boxes are allotments. Modules may leave space unused, and phase 3 can move modules closer together if they come out smaller.

| Module | Why the box and budget are realistic |
|---|---|
| RAM, registers | The prototype in `modules/memory_cell` holds 8 words of 8 bits in 65x4x41 blocks and reads in 10 rt. RAM is four of these layers plus an address decoder. The register file is two copies of one layer, one per read port. |
| ALU | A 2-bit adder slice built with `rsc/pla.py` measures 53x6x27 blocks and at most 8 rt from any input to carry out (`tests/test_adder_slice.py`). Four in a chain need 32 of the 48 rt. |
| ROM, decoder, PC | These are the AND-OR arrays of `rsc/pla.py`: 2 blocks per line and two torch delays per array. The sizes are estimates, no prototype was built. |
| Clock, display | Estimates, no prototype was built. |

## Wiring

`rsc/interconnect.py` generates all wires. Trunks run along x at dust height 3, one net per track. Branches to north-row ports run at height 5 and reach the trunk by a dust staircase. Branches to south-row ports run at height 1, are fed by a torch hanging from the trunk, and are inverted back by a second torch at the port.

The complete wiring is already generated and simulated with a repeater in every port. Measured delay from the cell in front of the driving port to the cell in front of the receiving port, slower of rising and falling edge:

<!-- generated:wires -->
| Driver | Sink | rt |
|---|---|---|
| alu.C | pc.C | 25 |
| alu.D | regfile.D | 15 to 17 |
| alu.Z | pc.Z | 25 |
| clock.P | alu.P | 27 |
| clock.P | display.P | 9 |
| clock.P | pc.P | 2 to 7 |
| clock.P | ram.P | 26 |
| clock.P | regfile.P | 17 |
| clock.RST | alu.RST | 27 |
| clock.RST | display.RST | 9 |
| clock.RST | pc.RST | 9 |
| clock.RST | regfile.RST | 17 |
| decoder.ADD | alu.ADD | 11 |
| decoder.AND | alu.AND | 11 |
| decoder.BC | pc.BC | 13 |
| decoder.BZ | pc.BZ | 13 |
| decoder.D | regfile.D | 6 to 7 |
| decoder.HALT | clock.HALT | 14 |
| decoder.JMP | pc.JMP | 13 |
| decoder.MRE | ram.MRE | 4 |
| decoder.MWE | ram.MWE | 4 |
| decoder.OR | alu.OR | 11 |
| decoder.OUTE | display.OUTE | 19 |
| decoder.RWE | regfile.RWE | 10 |
| decoder.SHR | alu.SHR | 11 |
| decoder.SUB | alu.SUB | 11 |
| decoder.XOR | alu.XOR | 11 |
| pc.PC | rom.A | 5 to 6 |
| ram.D | regfile.D | 12 to 13 |
| regfile.A | alu.A | 9 to 11 |
| regfile.A | display.V | 13 to 15 |
| regfile.A | ram.A | 12 to 13 |
| regfile.B | alu.B | 11 to 13 |
| regfile.B | ram.W | 12 to 13 |
| rom.I | decoder.I | 6 to 9 |
| rom.I | pc.T | 5 to 7 |
| rom.I | regfile.RA | 9 |
| rom.I | regfile.RB | 9 to 10 |
| rom.I | regfile.RD | 9 |
<!-- end -->

## Modules

x, y and z are relative to the module's own minimum corner.

<!-- generated:ports -->
### Clock and reset (`clock`)

Box 32x24x40. All ports at y = 5, z = 39.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| P1..3 | out | 20, 22, 24 | phase 1, capture: 8 rt pulse, open while 1 |
| RST | out | 26 | 1 while resetting |
| HALT | in | 28 | 1 = stop before the next P1 |

| From | To | Max rt | Condition |
|---|---|---|---|
| HALT | phase gate | 4 | HALT must be stable this long before P1 is due |

- START is a stone button at (0, 2, 12) and RESET one at (0, 2, 16), both facing west.
- START is ignored while running and while RST is 1.
- RST stays 1 for one full cycle plus 48 rt, so a pulse still in the loop dies first.

### Program counter and branching (`pc`)

Box 48x32x48. All ports at y = 5, z = 47.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| P1..3 | in | 2, 4 | open the next-PC latch |
| RST | in | 6 | 1 = clear PC to 0 |
| Z | in | 8 | zero flag |
| C | in | 10 | carry flag |
| JMP | in | 12 | 1 = always take the target |
| BZ | in | 14 | 1 = take the target if Z |
| BC | in | 16 | 1 = take the target if C |
| T0..5 | in | 18, 20, 22, 24, 26, 28 | branch target, instruction bits 5..0 |
| PC0..5 | out | 30, 32, 34, 36, 38, 40 | current program counter |

| From | To | Max rt | Condition |
|---|---|---|---|
| P3 | PC | 6 | rising P3 to stable PC |
| T, JMP, BZ, BC, Z, C | next-PC latch | 10 | setup before P1 rises |
| PC | next-PC latch | 26 | PC + 1 ready after a PC change, setup before P1 rises |
| P1 | next-PC latch | 6 | falling P1 to closed latch; hold the inputs that long |
| RST | PC | 24 | RST = 1 to PC = 0 |

### Program ROM (`rom`)

Box 72x40x56. All ports at y = 5, z = 55.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| A0..5 | in | 2, 4, 6, 8, 10, 12 | word address |
| I0..15 | out | 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38, 40, 42, 44 | instruction word |

| From | To | Max rt | Condition |
|---|---|---|---|
| A | I | 24 | address to stable instruction |

- Purely combinational. An empty word reads as 0x0000 (NOP).
- Each stored 1 is one torch, so the assembler only decides which torches exist.

### Instruction decoder and control (`decoder`)

Box 72x32x48. All ports at y = 5, z = 47.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| I0..15 | in | 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24 | instruction bits 7..0 and 15..12 |
| HALT | out | 26 | 1 for HLT |
| JMP | out | 28 | 1 for JMP |
| BZ | out | 30 | 1 for BZ |
| BC | out | 32 | 1 for BC |
| RWE | out | 34 | 1 if the instruction writes rd |
| D0..7 | out | 36, 38, 40, 42, 44, 46, 48, 50 | immediate for LDI, otherwise 0 (shared bus) |
| ADD | out | 52 | 1 for ADD |
| SUB | out | 54 | 1 for SUB |
| AND | out | 56 | 1 for AND |
| OR | out | 58 | 1 for OR |
| XOR | out | 60 | 1 for XOR |
| SHR | out | 62 | 1 for SHR |
| OUTE | out | 64 | 1 for OUT |
| MRE | out | 66 | 1 for LD |
| MWE | out | 68 | 1 for ST |

| From | To | Max rt | Condition |
|---|---|---|---|
| I | every output | 12 | instruction to stable controls |

- Opcode 15 must behave like NOP: every output 0.

### RAM (`ram`)

Box 96x40x56. All ports at y = 5, z = 55.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| A0..4 | in | 2, 4, 6, 8, 10 | byte address, ra bits 4..0 |
| W0..7 | in | 12, 14, 16, 18, 20, 22, 24, 26 | store data, rb |
| MRE | in | 28 | 1 = drive D with the addressed byte |
| MWE | in | 30 | 1 = store at P2 |
| P | in | 32 | write strobe |
| D0..7 | out | 34, 36, 38, 40, 42, 44, 46, 48 | byte read while MRE = 1, otherwise 0 (shared bus) |

| From | To | Max rt | Condition |
|---|---|---|---|
| A, MRE | D | 28 | address to stable data |
| A, W, MWE | write latch | 14 | setup before P2 rises |
| P2 | write latch | 14 | falling P2 to closed latch; hold A, W, MWE that long |

- No reset: contents survive RESET. The schematic ships with all bytes 0.

### Decimal display (`display`)

Box 64x40x56. All ports at y = 1, z = 0.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| V0..7 | in | 37, 39, 41, 43, 45, 47, 49, 51 | value, ra |
| OUTE | in | 53 | 1 = take a new value at P2 |
| P | in | 55 | write strobe |
| RST | in | 57 | 1 = clear to 0 |

| From | To | Max rt | Condition |
|---|---|---|---|
| V, OUTE | value latch | 6 | setup before P2 rises |
| P2 | value latch | 6 | falling P2 to closed latch; hold V, OUTE that long |
| P2 | lamps | 80 | rising P2 to the final digits |

- Three 5x9 seven-segment digits of redstone lamps in the plane x = 0, read from the west.
- Hundreds at the north end. Leading zeros are dark, value 0 shows a single 0.

### Register file and write-back latch (`regfile`)

Box 96x32x56. All ports at y = 1, z = 0.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| RB0..2 | in | 3, 5, 7 | source register b, instruction bits 5..3 |
| RA0..2 | in | 9, 11, 13 | source register a, instruction bits 8..6 |
| RD0..2 | in | 15, 17, 19 | destination register, instruction bits 11..9 |
| RWE | in | 21 | 1 = write rd at P2 |
| P1..2 | in | 23, 25 | open the write-back latch |
| RST | in | 27 | 1 = clear r1..r7 |
| A0..7 | out | 29, 31, 33, 35, 37, 39, 41, 43 | value of register a |
| B0..7 | out | 45, 47, 49, 51, 53, 55, 57, 59 | value of register b |
| D0..7 | in | 61, 63, 65, 67, 69, 71, 73, 75 | result bus into the write-back latch |

| From | To | Max rt | Condition |
|---|---|---|---|
| RA, RB | A, B | 20 | register number to stable value |
| P2 | A, B | 24 | rising P2 to stable new values |
| D | write-back latch | 4 | setup before P1 rises |
| P1 | write-back latch | 6 | falling P1 to closed latch; hold D that long |
| P2 | registers | 14 | falling P2 to closed registers; hold RD, RWE that long |
| RD, RWE | write strobe gate | 10 | setup before P2 rises |
| RST | A, B | 40 | RST = 1 to all registers 0 |

- r0 has no storage: it reads 0 and writes to it are dropped.
- The write-back latch must be closed before P2 opens a register.

### ALU and flags (`alu`)

Box 96x48x56. All ports at y = 1, z = 0.

| Port | Direction | x, in bit order as named | Meaning |
|---|---|---|---|
| A0..7 | in | 3, 5, 7, 9, 11, 13, 15, 17 | operand a |
| B0..7 | in | 19, 21, 23, 25, 27, 29, 31, 33 | operand b |
| ADD | in | 35 | 1 = ADD |
| SUB | in | 37 | 1 = SUB |
| AND | in | 39 | 1 = AND |
| OR | in | 41 | 1 = OR |
| XOR | in | 43 | 1 = XOR |
| SHR | in | 45 | 1 = SHR |
| P1..2 | in | 47, 49 | open the flag capture latch |
| RST | in | 51 | 1 = clear Z and C |
| Z | out | 53 | zero flag of the last ALU instruction |
| C | out | 55 | carry flag of the last ALU instruction |
| D0..7 | out | 57, 59, 61, 63, 65, 67, 69, 71 | result, 0 if no operation is selected (shared bus) |

| From | To | Max rt | Condition |
|---|---|---|---|
| A, B, operation | D | 48 | operands to stable result |
| A, B, operation | flag capture latch | 54 | setup before P1 rises |
| P1 | flag capture latch | 6 | falling P1 to closed latch; hold operands that long |
| P2 | flag latch | 6 | falling P2 to closed latch; hold the operation that long |
| P2 | Z, C | 8 | rising P2 to stable flags |
| RST | Z, C | 24 | RST = 1 to Z = C = 0 |

- At most one operation input is 1.
- C is the carry out of ADD, NOT borrow for SUB, the bit shifted out for SHR, else 0.
<!-- end -->

## Simulator and Minecraft 26.3

`sim/` drives the redstone engine of MCHPRS, pinned to commit 3c93c33. That commit implements 1.21.8. Its README still says 1.20.4.

I compared the 26.3 server's bytecode with the MCHPRS source for repeaters, comparators, torches, lamps and dust. The parts I checked agree: delays of 1 to 4 rt for repeaters, 1 rt for torches and comparators, 2 rt for lamps switching off, repeater locking, comparator subtraction and dust strength rules. This was a reading of the code, not a run of the game.

Known differences:

- MCHPRS has no torch burnout. The driver counts switch-offs per torch in its reference engine.
- The order in which neighbours are updated can differ. The design leaves at least 2 rt between events that must not swap.
- MCHPRS simulates everything as loaded. In the game every chunk of the build must be loaded and ticking.
- 26.3 ships an optional "Redstone Experiments" data pack that changes how dust updates spread. It is off by default and was not tested.

Schematics are Sponge version 2 with data version 5023, the value in the 26.3 server's `version.json`. The target is one line in `rsc/versions.json`. WorldEdit 7.4.6 lists 26.3 as supported.
