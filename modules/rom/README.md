# Program ROM

64 words of 16 bits, combinational. The blocks measure 44x24x54 (box: 72x40x56), minimum corner (1, 0, 2). `generate.py` describes the layout.

```shell
python -m modules.rom.generate                                             # rom.schem, Fibonacci
python -m modules.rom.generate programs/multiply.asm -o multiply_rom.schem # any program
```

## Measured delays

Address to stable instruction: at most 15 rt, budget 24 rt. The fastest output change seen is 7 rt after the address change. Both come from all 4,032 address changes with six different contents, port repeaters included. Test output: `reports/rom_tests.txt`.

## Changing the program in the world

1. Press RESET and wait until it finishes. The schematic is saved at rest with address 0, so the PC has to be 0.
2. Paste the new ROM .schem at the ROM's minimum corner, with air (no `-a`). The paste position is the module's own (0, 0, 0), which is the north-west bottom corner of its box. All ROMs differ only in their torches, so the old program is removed completely.

Single bits can also be changed by hand. Bit b of word n is 1 if a torch hangs at x = 14 + 2b, y = 6 * (n div 16) + 2, z = 9 + 2 * (n mod 16), on the south side of the white block.

Both methods are untested in the real game. The simulator only shows that a freshly loaded ROM is at rest and reads correctly.
