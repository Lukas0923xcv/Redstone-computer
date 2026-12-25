# Game computer

An 8-bit computer for Minecraft Java 26.3 made of vanilla redstone, with a screen of 16 x 16 lamps and four keys. Python generates every block. The complete build runs in the MCHPRS redstone engine in step with an emulator, lamps included. It has not been run in Minecraft itself. [game_report.md](../reports/game_report.md) lists what was tested and what is left to check.

`game_computer.schem` holds Pong, `breakout_computer.schem` Breakout. The first computer with the decimal display is still in `computer.schem`.

## Pasting with Litematica

138 x 56 x 170 blocks (x, y, z), 98,620 blocks. Use a single player creative world with commands, because Litematica pastes there without block updates.

1. Put the file into `~/.minecraft/schematics`.
2. Stand on the ground where the north-west corner should be. The computer extends east (+x), south (+z) and up. Load the chunks: `/forceload add ~ ~ ~137 ~169`
3. From the same spot open Litematica's Load Schematics, choose the file with "Create placement" on, and load it.
4. Hold a stick, set the mode to "Paste Schematic in world" with Ctrl + scroll, and press the hotkey for `executeOperation` (set one under Configuration menu > Hotkeys, it has none by default).
5. Disable the placement, so that no ghost blocks cover the real ones.

With WorldEdit 7.4.6: `//schem load game_computer`, `//perf neighbors off`, `//paste`, `//perf neighbors on`.

## Playing

The screen and the buttons are on the south side. Stand south of the build and look north. Positions are relative to the paste position.

| Part | Position | |
|---|---|---|
| START (lime), RESET (magenta) | (36, 1, 169), (40, 1, 169) | the lamp between them is lit while a program runs |
| K0, K1 (blue) | (30, 2, 169), (30, 1, 169) | left player up and down; Breakout: left and right |
| K2, K3 (orange, red) | (44, 2, 169), (44, 1, 169) | right player up and down; Breakout: left and right |
| Screen | x 18 to 65, y 24 to 54, z 158 | |

Press START. The program first draws the court. RESET and then START begins a new game. A reset takes 208 redstone ticks and clears registers and screen. Tap the keys: one press moves the paddle once. A press while the same key still waits is merged with it.

Pong ends when one side has 8 points, shown by the lamps in the top row. Breakout ends when all bricks are gone or the ball reaches the bottom.

## Speed

One redstone tick is 2 game ticks.

| | Redstone ticks | Game ticks |
|---|---|---|
| Short instruction (LDI, branches, IN) | 69 | 138 |
| Normal instruction (ALU) | 86 | 172 |
| Long instruction (LD, ST, pixels) | 119 | 238 |
| One step of the ball in Pong | 188 | 376 |
| START until the ball moves in Pong | 11,751 | 23,502 |

So at `/tick rate 200` the ball moves every 1.9 s and drawing the court takes 2 min, at `/tick rate 1000` every 0.4 s and 24 s. How fast your computer can go is not known. `/tick query` shows the time per tick: raise the rate until it no longer keeps up. During Pong about 230 blocks change per game tick, and that is the server's work.

## Your own games

[ARCHITECTURE.md](ARCHITECTURE.md) has the instructions, `programs/pong.asm` and `programs/breakout.asm` are examples. A program has at most 128 instructions.

```shell
python -m console.emulator programs/game.asm                       # play it in the terminal, keys w s i k
python -m console.computer programs/game.asm --steps 500           # compare build and emulator
python -m console.computer programs/game.asm -o game.schem         # a complete computer with this program
python -m console.computer programs/game.asm --rom rom.schem       # only the ROM
```

The ROM file has the same paste position as the computer. For WorldEdit that is enough to exchange the program: RESET, then paste it without `-a`. Litematica does not replace existing blocks by default, so with Litematica paste a complete computer into an empty area.

- The 32 bytes of RAM are the picture. Pixel (x, y) is number 16 * y + x.
- `MOVE rd, ra, rb` moves the pixel at ra by rb. If something is in the way, nothing moves and C = 1. `BN loop` repeats until there is a hit or a key.
- LD and ST use address (ra div 2) mod 32: 4 * y for the left half of a row, 4 * y + 2 for the right half.
- Two instructions that run alternately cost the server least if they differ in few bits. `pong.asm` shows how at address 34.

## Generator

`python -m console.modules.<name>.generate` rebuilds a module: clock, pc, rom, control, regfile, alu or screen. `python -m console.floorplan` searches positions for them, `python -m console.timing` shows what sets the clock. After a change of the floor plan, copy the new spacing into `SPACING` of the clock's generator. Tests: `pytest -n 4 tests/test_console_*.py`.
