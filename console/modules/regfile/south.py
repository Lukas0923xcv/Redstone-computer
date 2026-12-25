"""Everything between the array and the south face: decoding of the register numbers, the gate
for writing, reset of the address lines, and the ports.

The parts in this file are placed by hand. The wires that join them to the ports were found by
a random search over legal redstone paths and are stored as coordinates in wires.py.

Write side. Each address line of the upper copy ends in the dust (x, 9, 42). Torches under or
beside that dust feed it:

    true lines of RD0 and RD1      the port's own wire, from (x, 8, 43)
    inverted lines                 a torch at (x, 7, 42) on a gate block at (x, 7, 43)
    both lines of RD2              such a torch too, with the net `g` as a second input, so that
                                   all registers are deselected while g = 1

    g = NOT P2 or NOT RWE or INH

A line of NOT RST at y 10 has a torch over every line's end. During reset all address lines,
true and inverted, are 1, which opens every register.

Read side. A pair of lines (true, inverted) shares one torch, and both copies are alike.
"""
from .array import BITS, LAYER, READ, ROWS, START, WRITE, line
from .north import DEPTH, data_x
from .wires import ARRIVAL, BLOCKS, FACE, PORTS, WIRES

Z0 = DEPTH + 1                   # first row of the array
TURN = 44                        # row of the NOT RST line
_LOWER = LAYER                   # levels of the address lines, lower and upper copy
_UPPER = 2 * LAYER


def fed_by_wire(bit, value):
    """Lines that a port's wire feeds directly; a torch feeds the others."""
    return value and bit < 2


def address_levels(x0):
    """{(floor of the copy, column): strength on the first cell of the address line}"""
    out = {}
    for c, (_, bit, v) in WRITE.items():
        top = ARRIVAL[x0 + c, 8, 43] - 1 if fed_by_wire(bit, v) else 15  # at (x, 9, 42)
        out[LAYER, c] = top - 1 - (41 - Z0 - START[c])
    for y in (0, LAYER):
        for c, (_, _, v) in READ.items():
            level, z = (ARRIVAL[x0 + c, y + LAYER, 42], 42) if v else (15, 40)
            out[y, c] = level - (z - Z0 - START[c])
    return out


def write_side(g, x0, reset):
    """reset: dust in the first row of the array where NOT RST leaves, and its strength."""
    lits = {x0 + c: (bit, v) for c, (_, bit, v) in WRITE.items()}
    (x, y, z), level = reset
    *_, level = line(g, [(x, y, k) for k in range(z + 1, TURN)], "south", level - 1, end=4)
    g.dust((x, y, TURN))
    line(g, [(k, y, TURN) for k in range(x + 1, max(lits) + 1)], "east", level - 2,
         {(k, y, TURN) for k in lits})
    for x, (bit, v) in lits.items():
        for z in range(START[x - x0] + Z0 + 1, 42):
            g.dust((x, _UPPER, z))
        g.dust((x, 9, 42))
        g.wall_torch((x, 9, 43), "north")
        if fed_by_wire(bit, v):
            g.dust((x, 8, 43))
        else:
            g.solid((x, 7, 43))
            g.wall_torch((x, 7, 42), "north")
    at = {key: x for x, key in lits.items()}
    for bit in (0, 1):                                      # from the true line's wire to the
        x = (at[bit, 0] + at[bit, 1]) // 2                  # gate block of the inverted line
        g.dust((x, 7, 43))
        g.solid((x, 7, 44))                                 # keeps this dust pointing at it
    true, inverted = at[2, 1], at[2, 0]
    for x in (true - 2, true - 1, inverted + 1, inverted + 2):
        g.dust((x, 7, 43))                                  # NOT RD2 and RD2
    for c in ((true, 7, 44), (inverted, 7, 44), *((k, 7, 45) for k in range(true, inverted + 1))):
        g.dust(c)                                           # g


def read_side(g, x0):
    pairs = {}
    for c, (_, bit, v) in READ.items():
        pairs.setdefault(bit, {})[v] = x0 + c
    for y in (_LOWER, _UPPER):
        for pair in pairs.values():
            x, m, n = pair[1], pair[1] + 1, pair[0]
            for z in range(START[x - x0] + Z0 + 1, 43):
                g.dust((x, y, z))
            for z in range(START[n - x0] + Z0 + 1, 41):
                g.dust((n, y, z))
            g.dust((m, y - 1, 41))
            g.solid((m, y - 1, 40))
            g.solid((n, y - 1, 41))
            g.torch((n, y, 41))
            if y == _LOWER:                                 # keeps the upper copy's lines off
                for z in range(START[x - x0] + Z0 + 1, 42):
                    g.solid((x, y + 1, z))
                for z in range(START[n - x0] + Z0 + 1, 41):
                    g.solid((n, y + 1, z))


def ports(g, x0):
    ins, outs = {}, {}
    slots = {**PORTS, **{f"A{b}": data_x(x0, b) + 4 for b in BITS}}
    for name, x in slots.items():
        table, way = (outs, "south") if name[0] in "AB" else (ins, "north")
        g.repeater((x, 1, FACE), way)
        table[name] = (x, 1, FACE), way
        if x == 0:                                          # leaves the outer column at once
            g.solid((0, 1, FACE - 1))
            g.dust((1, 1, FACE - 1))
        elif x == 2 and way == "north":                     # dust here would touch slot 0's
            g.repeater((2, 1, FACE - 1), "north")
            g.dust((2, 1, FACE - 2))
        else:
            g.dust((x, 1, FACE - 1))
    for b in BITS:
        for z in range(Z0 + ROWS * 6 + 1, FACE - 1):
            g.dust((slots[f"A{b}"], 1, z))
        for z in range(Z0 + ROWS * 6 + 1, 42):
            g.dust((slots[f"A{b}"], LAYER + 1, z), "glass" if z == 41 else "stone")
    return ins, outs


def south(g, x0, reset):
    """Returns the input and output ports."""
    ins, outs = ports(g, x0)
    write_side(g, x0, reset)
    read_side(g, x0)
    for kind, cells in BLOCKS.items():
        for c in cells:
            g.set(c, kind)
    for dust, repeaters, torches in WIRES.values():
        for c in dust:
            g.dust(c)
        for c, way in repeaters:
            g.repeater(c, way)
        for c, away in torches:
            g.wall_torch(c, away) if away else g.torch(c)
    return ins, outs
