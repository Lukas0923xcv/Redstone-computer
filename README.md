# Redstone computer

There are two computers here. The newer one has a 16 x 16 pixel screen, four keys and plays Pong and Breakout: [console/README.md](console/README.md), `game_computer.schem` and `breakout_computer.schem`. The rest of this page is about the first one with the decimal display.

An 8-bit computer for Minecraft Java 26.3, made of vanilla redstone. Python generates every block, and the finished computer runs in the MCHPRS redstone engine in step with an emulator. It has not been run in Minecraft itself yet. [reports/test_report.md](reports/test_report.md) lists what was tested and what is left to check in the game.

`computer.schem` holds the Fibonacci program. It counts 0, 1, 1, 2, 3, 5 and so on up to 233 and then halts.

## Pasting

You need WorldEdit 7.4.6 (the release for 26.3), permission to use commands, and an empty area of 328 x 38 x 201 blocks (x, y, z). The build is 117,151 blocks.

1. Put `computer.schem` into WorldEdit's `schematics` folder.
2. Stand where the north-west bottom corner should be. The computer extends to the east (+x), south (+z) and up from the block you stand in.
3. Keep every chunk loaded, all 21 x 13 of them (up to 22 x 14 if you don't start on a chunk border). From the same spot:

   ```
   /forceload add ~ ~ ~167 ~200
   /forceload add ~168 ~ ~327 ~200
   ```

   Two commands are needed because one accepts at most 256 chunks. A partly loaded computer loses signals and computes wrong results. `/forceload remove` with the same coordinates undoes this.
4. Paste without block updates, so that no part switches while others are still missing:

   ```
   //schem load computer
   //perf neighbors off
   //paste
   //perf neighbors on
   ```

`//rotate 90`, `180` or `270` before `//paste` is fine. All four directions are tested in the simulator. The directions below are for the unrotated build, and the `/forceload` area has to be turned as well.

## Running

Go to the west side and look east. Positions are relative to the paste position.

| Part | Position |
|---|---|
| START button, lamp above it lit while running | (0, 2, 28) |
| RESET button, lamp above it lit while resetting | (0, 2, 32) |
| Decimal display, three digits | x 0, y 21 to 29, z 165 to 183 |

Press START. When the program reaches HLT, the START lamp goes out and the display keeps its value. To run it again, press RESET, wait until its lamp goes out (about 29 s), and press START. RESET clears the registers, flags, program counter and display. RAM keeps its contents.

One instruction takes 150 redstone ticks, which is 15.0 s at 20 ticks per second.

| Program | Instructions | Time at 20 TPS | With `/tick rate 100` | Display at the end |
|---|---|---|---|---|
| `fibonacci.asm` | 79 | 20 min | 4 min | 233 |
| `multiply.asm`, 13 * 11 | 52 | 13 min | 3 min | 143 |
| `ram_test.asm` | 453 | 113 min | 23 min | 32 |

`/tick rate 100` is a vanilla command and changes no logic, if your machine keeps up. `/tick rate 20` goes back to normal.

## Your own program

Instructions are in the [instruction table](ARCHITECTURE.md), examples in `programs/`. A program has at most 64 instructions. The assembler accepts labels, `.equ`, comments, and MOV, CMP and TST as shorthands.

```shell
python -m rsc.emulator programs/multiply.asm --trace           # try it out first
python -m rsc.computer programs/multiply.asm --rom rom.schem   # only the ROM
python -m rsc.computer programs/multiply.asm -o new.schem      # a whole new computer
python -m rsc.computer programs/multiply.asm                   # simulate it, compare with the emulator
```

`roms/` has ready ROM files for the three programs. To change the program of a computer that is already in the world, press RESET, wait until its lamp is out, stand on the original paste position and paste the ROM file with the four commands above. Don't use `-a`, because the air has to remove the old program's torches. If you rotated the computer, rotate the ROM the same way.

## Setup for the generator and tests

Needs Python 3.11 or newer and Rust.

```shell
pip install -r requirements.txt
cd sim && cargo build --release && cd ..
pytest -n 4
```

`python -m modules.<name>.generate` rebuilds one module: clock, pc, rom, decoder, regfile, ram, display or alu. Each module's `.schem` is in its folder. [ARCHITECTURE.md](ARCHITECTURE.md) describes the design and all ports, [PROGRESS.md](PROGRESS.md) the state of the work.
