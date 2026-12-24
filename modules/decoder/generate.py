"""Instruction decoder and control: two AND-OR arrays stacked on top of each other.

Both use the crossing from rsc/pla.py, turned so that inputs and outputs run along z:

    literal line along z   \\  a torch per literal: the product line below is on
    product line along x   /  unless every literal is 1
    output line along z       a torch per product: on if one of its products is true

Control array, dust at y = 5 / 3 / 1: opcode -> 14 products -> 14 control lines, which climb
to the ports at y = 5. Immediate array above it, dust at y = 11 / 9 / 7: D<i> = LDI and I<i>.
The two meet only at the opcode ports, where a torch tower feeds the upper array.
"""
from pathlib import Path

from rsc import isa
from rsc.arch import ALU_OPS, DECODER
from rsc.blocks import Grid, run_wire
from rsc.sim import Sim

OPCODE = ["I12", "I13", "I14", "I15"]
FACE = DECODER.size[2] - 1
BEND = FACE - 5         # southernmost row in which an opcode line turns east
CONTROL_ROW = BEND - 8  # first product row north of all bends
IMMEDIATE_ROW = FACE - 8
OUTPUT_OF = {"HLT": "HALT", "OUT": "OUTE", "LD": "MRE", "ST": "MWE"}
# South to north. Long product lines go first, so that their literal and output lines are short.
ROWS = ["ST", "LD", "OUT", "SHR", "XOR", "OR", "AND", "SUB", "ADD", "LDI", "BC", "BZ", "JMP", "HLT"]
LITERAL, PRODUCT, OUTPUT = "light_blue_concrete", "yellow_concrete", "lime_concrete"


def controls(op):
    """Control outputs that are 1 for a mnemonic. D is separate."""
    out = {OUTPUT_OF.get(op, op)} & {p.name for p in DECODER.ports}
    return out | ({"RWE"} if op in isa.WRITES_RD else set())


def port_x(name):
    return DECODER.port(name).x


def northward(first, last):
    return range(first, last - 1, -1)


def product(g, y, z, literals, outputs):
    """One product line. literals: columns that must be 1; outputs: columns it switches on."""
    sources = [(x + 1, y, z) for x in literals]
    taps = [(x, y, z) for x in outputs]
    xs = [p[0] for p in sources + taps]
    run_wire(g, [(x, y, z) for x in range(min(xs), max(xs) + 1)], "east", None,
             sources=sources, keep_dust=taps, block=PRODUCT)
    for x in literals:
        g.wall_torch((x + 1, y + 1, z), "east")
    for x in outputs:
        g.wall_torch((x, y - 1, z + 1), "south")


def control_array(g):
    row_z = {op: CONTROL_ROW - 2 * i for i, op in enumerate(ROWS)}
    column = {}
    for i, name in enumerate(OPCODE):
        x, bend = port_x(name), BEND - 2 * (3 - i)
        true, false = port_x("I12") + 4 * i, port_x("I12") + 4 * i + 2
        column[name, 1], column[name, 0] = true, false
        last = {bit: min(z for op, z in row_z.items() if isa.OPS[op][0] >> i & 1 == bit)
                for bit in (0, 1)}
        g.repeater((x, 5, FACE - 3), "north", block=LITERAL)
        level, _ = run_wire(g, [(x, 5, z) for z in northward(FACE - 4, bend)], "north", 15,
                            block=LITERAL)
        for cell in range(x + 1, false):
            g.dust((cell, 5, bend), LITERAL)
        g.solid((false, 5, bend), LITERAL)
        g.wall_torch((false, 5, bend - 1), "north")
        for bit, start, strength in ((1, bend - 1, level - (true - x) - 1), (0, bend - 2, 15)):
            taps = [z for op, z in row_z.items() if isa.OPS[op][0] >> i & 1 == bit]
            run_wire(g, [(column[name, bit], 5, z) for z in northward(start, last[bit])], "north",
                     strength, keep_dust=[(column[name, bit], 5, z) for z in taps], block=LITERAL)
    drivers = {}
    for op, z in row_z.items():
        outs = [port_x(o) for o in controls(op)]
        for x in outs:
            drivers.setdefault(x, []).append(z + 1)
        product(g, 3, z, [column[n, isa.OPS[op][0] >> i & 1] for i, n in enumerate(OPCODE)], outs)
    for x, zs in drivers.items():
        # The climb to y = 5 is dust only and uses up four levels, the port needs one.
        run_wire(g, [(x, 1, z) for z in range(min(zs), FACE - 4)], "south", None,
                 sources=[(x, 1, z) for z in zs], final=5, block=OUTPUT)
        for step in range(1, 5):
            g.dust((x, 1 + step, FACE - 5 + step), OUTPUT)


def immediate_array(g):
    rows = {bit: IMMEDIATE_ROW - 2 * bit for bit in range(8)}
    needed = {n: isa.OPS["LDI"][0] >> i & 1 for i, n in enumerate(OPCODE)}
    for name, bit in needed.items():
        x = port_x(name)
        g.solid((x, 5, FACE - 2), LITERAL)
        g.torch((x, 6, FACE - 2))
        g.solid((x, 7, FACE - 2), LITERAL)
        y = 8
        if bit:
            g.torch((x, 8, FACE - 2))
            g.solid((x, 9, FACE - 2), LITERAL)
            y = 10
        for step in range(12 - y):
            g.dust((x, y + step, FACE - 2 - step), LITERAL)
        start = FACE - 2 - (11 - y)
        run_wire(g, [(x, 11, z) for z in northward(start - 1, min(rows.values()))], "north", 14 - (11 - y),
                 keep_dust=[(x, 11, z) for z in rows.values()], block=LITERAL)
    for bit, z in rows.items():
        x, out = port_x(f"I{bit}"), port_x(f"D{bit}")
        for step in range(1, 7):
            g.dust((x, 5 + step, FACE - 1 - step), LITERAL)
        run_wire(g, [(x, 11, k) for k in northward(FACE - 8, z)], "north", 8,
                 keep_dust=[(x, 11, z)], block=LITERAL)
        product(g, 9, z, [x] + [port_x(n) for n in OPCODE], [out])
        run_wire(g, [(out, 7, k) for k in range(z + 1, FACE - 2)], "south", 15,
                 keep_dust=[(out, 7, z + 1)], final=3, block=OUTPUT)
        g.dust((out, 6, FACE - 2), OUTPUT)


def build():
    """(grid, inputs, outputs); grid (0,0,0) is the minimum corner of the module's box."""
    g, inputs, outputs = Grid(), {}, {}
    for p in DECODER.ports:
        cell, travel = DECODER.cell(p)
        colour = LITERAL if p.dir == "in" else OUTPUT
        g.repeater(cell, travel, block=colour)
        g.dust((p.x, 5, FACE - 1), colour)
        (inputs if p.dir == "in" else outputs)[p.name] = (cell, travel)
    control_array(g)
    immediate_array(g)
    return g, inputs, outputs


if __name__ == "__main__":
    grid, _, _ = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("decoder.schem")
    grid.save(path)
    print(path, "bounds", *grid.bounds(), "blocks", len(grid.cells))
