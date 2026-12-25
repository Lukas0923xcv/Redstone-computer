# ALU of the game computer

`python -m console.modules.alu.generate` writes `alu.schem`, `python -m console.modules.alu.measure` writes `delays.json`. Tests: `tests/test_console_alu.py`, output in `test_output.txt`.

| | This ALU | First computer | Limit |
|---|---|---|---|
| Box x, y, z | 63 x 8 x 18 | 95 x 22 x 56 | 72 x 24 x 48 |
| Blocks | 3,193 | 14,683 | |
| Block changes per instruction, 200 random ones | 2,640 | 9,460 | |

## How it works

`netlist.py` has the logic. The operation is coded in a few rows of dust that all bits share, and comparators next to the rows combine them with A and B. The carry runs through one comparator per bit. A gate at the output holds D at 0 while no ADD, SUB, AND, OR or XOR is selected; the shift path has its own.

Bits are 6 blocks wide, with operation ports and row drivers in 8 columns to the west and the flags in 8 columns to the east. A and B enter on the north face, D leaves on the south face.

Positions come from a search. `search/place.cpp` puts the parts of a netlist in a box and joins them with dust by simulated annealing, and `layout_slice.txt`, `layout_west.txt` and `layout_east.txt` are its results. `generate.py` repeats the slice eight times, joins the ends and adds repeaters where a signal would get too weak. A new layout only has to be saved over the old one:

    g++ -O3 -march=native -std=c++17 -o /tmp/place console/modules/alu/search/place.cpp
    python -m console.modules.alu.search.spec slice 8 18 > /tmp/slice.txt
    python console/modules/alu/search/improve.py /tmp/place /tmp/slice.txt /tmp/best.txt 10

A finished layout says `miss 0` and has no `unplaced` line. The ends have to be searched again after a change of the slice.

## Delays in rt

| From | To | Measured | Budget |
|---|---|---|---|
| A, B, operation | D | 22 | 24 |
| A, B, operation | flag capture latch | 25 | 28 |
| P1 falling | flag capture latch closed | 3 | 5 |
| HIT, FE | flag latch, setup before P2 | 0 | 4 |
| P2 falling | flag latch closed | 4 | 5 |
| P2 rising | Z, C | 6 | 8 |
| RST | Z = C = 0 | 8 | 24 |
| operation falling | D = 0 | 9 | 12 (asked for by the lead) |

The 22 rt are for a late operation signal. When the operation is already there and only A and B change, D is stable after 20 rt.

## Tests

MCHPRS with 1.21.8 rules, both engines, four rotations, three positions. Nothing was run in Minecraft itself.

I removed each of the 291 torches, repeaters and comparators in turn. The tests failed for 288 of them. The other three are the output gates of bits 0 to 2, which settle early enough to meet the limits without a gate; they stay so that D does not depend on when A and B arrive.
