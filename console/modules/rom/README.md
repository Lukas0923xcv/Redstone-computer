# Program ROM

128 words of 16 bits, combinational. 50 x 35 x 47 blocks, minimum corner (1, 0, 0). `generate.py` describes the layout. This needs the ROM size (52, 36, 48) in `console/arch.py`, see `console/INTERFACE_CHANGES.md`.

```shell
python -m console.modules.rom.generate                       # rom.schem, Pong
python -m console.modules.rom.generate prog.asm -o x.schem   # any program
```

## Ports

All at y = 1. Addresses enter on the north face (z = 0), instructions leave on the south face (z = 46).

| Port | x |
|---|---|
| A0..A3 | 18, 22, 26, 30 |
| A4..A6 | 36, 40, 44 |
| I0..I7 | 2, 4, .. 16 |
| I8..I15 | 34, 36, .. 48 |

## Measured

Address to stable instruction: at most 14 rt, budget 14, so there is no reserve. No output changes earlier than 9 rt after the address. Both include the port repeaters.

Block changes per read with random contents: 2,900 for the next address. The first computer's ROM needs 5,100 with half the words. Pong needs 2,500 per instruction.

## Changing the program in the world

Press RESET, then paste the new ROM at the same corner, with air. ROMs differ only in torches: bit b of word n is 1 if a torch hangs at x = port x of I<b>, y = 4 * (n div 16) + 2, z = 10 + 2 * (n mod 16), on the south side of the white block. This is untested in the real game.
