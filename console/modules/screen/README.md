# Screen

`screen.schem` is the module at rest with a dark screen. Its box is 56 x 48 x 39 (x, y, z), 24,430 blocks; the limit is 56 x 48 x 48. It is the RAM and the display in one: every pixel is one latch with three lamps.

```shell
python -m console.modules.screen.generate    # writes screen.schem
python -m console.modules.screen.measure     # measures the delays, writes delays.json (2 min)
python -m console.modules.screen.place       # new gate positions and wires, writes layout.json
pytest -n 4 tests/test_console_screen.py
```

- `array.py`: 16 x 16 pixels, 3 blocks wide and 2 high each, lamps in the south.
- `columns.py`, `rows.py`: decoders under and west of the array.
- `control.py`: everything between the ports and the decoders. The gates are listed in `GATES`.
- `place.py`, `route.cpp`: find positions and wires for these gates by annealing and negotiated routing, and store them in `layout.json`. The generator only reads that file. About half of the seeds give a result.
- `drive.py`: runs instructions on the module and on a model in Python.

| From | To | Measured rt | Budget rt |
|---|---|---|---|
| W, PIX, SET, CLR | HIT, INH | 27 | 26 |
| W, MRE | M | 26 | 26 |
| W, B, MWE | setup before P2 rises | 17 | 26 |
| P2 falls | W, B and controls may change | 5 | 14 |
| P1 falls | A may change | 2 | 5 |
| P2 rises | old pixel cleared | 55 | 60 |
| RST = 1 | screen dark | 32 | 60 |
| P2 rises | HIT, INH may change | 25 | at least 20 |
| controls fall | M, HIT, INH = 0 | 9 | 10 |

HIT and INH miss their budget by 1 rt. The lead accepted this on 2026-12-25. The delays are the worst ones over random instructions, not proven bounds.

A free MOVE writes twice. P2 writes the new pixel. A pulse then runs down a chain of repeaters, puts the latched A on the address lines and clears that pixel. Until 55 rt after P2 the screen ignores W and the controls. The next P1 may come 54 rt after P2 rises, which the tests do back to back.

Block changes per instruction, average of about 20 random ones each: ST 19,400, LD 23,600, TEST 12,300, PLOT 19,700, ERASE 13,600, MOVE 33,800. An instruction that does not use the screen causes 1,100, because the address lines then select nothing.

For the integration:

- All ports are at y = 1. North face, x: B0 2, B1 4, then W and A in pairs W0 6, A0 8, W3 10, A3 12, W6 14, A6 16, W1 18, A1 20, W4 22, A4 24, W7 26, A7 28, W2 30, A2 32, W5 34, A5 36, then M0..M7 at 38 to 52.
- West face, z: SET 4, CLR 6, B2 8, B3 10, B4 12, P1 14, P2 16, RST 18, B7 20.
- East face, z: B5 2, PIX 8, HIT 10, INH 12, MWE 14, MRE 16, B6 18.
- `pixel_lamps(x, y)` gives the lamps of a pixel, y = 0 at the top.
- A schematic of a freshly settled grid has random pixels. `at_rest()` clears them.

To check in vanilla 26.3: everything here ran in MCHPRS only. The parts that most deserve a look are the wires that go down on stone two levels apart (the stacks at x = 1 and x = 3 in the west) and the torches that renew a staircase.
