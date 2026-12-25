"""Instruction decoder and immediate gates of the control module.

An AND plane of three wire layers, fed from its middle:

    y = 5  literal rows along x, one per opcode bit and polarity, plus I0 and I1
    y = 3  one product line per column along z. A torch under every literal row it needs:
           the line is off only while all its literals are 1
    y = 1  output wires. A torch below the product line switches them on while it is off

FE, RWE, ADD, LONG and SHR are 1 for several products, so they are collected in rows at y = 1.
SHORT is NOR of FE and LONG. LDI has its own gate right behind the opcode ports, because the
immediate then passes two more gates (north edge, 4 columns per bit).
"""
from rsc.blocks import run_wire

SOUTH = 29                       # row of the south ports
TRUE_ROW = {"I14": 6, "I13": 10, "I12": 14, "I15": 18}   # the inverted literal is 2 rows south
I0_ROW, I1_ROW = 4, 6            # I1 uses the west end of a row that is I14 in the east
FEED = {"I12": 28, "I14": 30, "I13": 32, "I15": 34}      # x of the opcode ports
ZONE = {"I12": 30, "I14": 30, "I13": 32, "I15": 32}      # x where a literal row is fed
IMMEDIATE = {3: 4, 2: 8, 1: 12, 0: 16, 4: 20, 5: 36, 6: 40, 7: 44}   # x of I<b>, D<b> is at + 2
LDI_FEED = 26
# x: (product, {input: value}); I8 and the keys join at the edges
PRODUCTS = {
    20: ("IN", {"I15": 1, "I14": 0, "I13": 0, "I12": 0, "I0": 1}),
    22: ("SET", {"I15": 1, "I14": 0, "I13": 1, "I12": 0, "I0": 1}),
    24: ("CLR", {"I15": 1, "I14": 0, "I13": 1, "I12": 0, "I1": 1}),
    26: ("JK", {"I15": 1, "I14": 0, "I13": 1, "I12": 1}),          # and I8
    28: ("HALT", {"I15": 1, "I14": 1, "I13": 1, "I12": 0}),
    34: ("LOAD_OR_PIX", {"I15": 1, "I14": 0, "I12": 0}),
    36: ("ADD_ON", {"I15": 1, "I13": 1}),  # pixels, jumps, HLT, BN: steady while MOVE and BN alternate
    38: ("SHR", {"I15": 0, "I14": 1, "I13": 1, "I12": 0}),
    40: ("XOR", {"I15": 0, "I14": 1, "I13": 0, "I12": 1}),
    42: ("OR", {"I15": 0, "I14": 1, "I13": 0, "I12": 0}),
    44: ("AND", {"I15": 0, "I14": 0, "I13": 1, "I12": 1}),
    46: ("SUB", {"I15": 0, "I14": 0, "I13": 1, "I12": 0}),
    48: ("CE", {"I15": 0, "I14": 0, "I13": 0, "I12": 1}),
    50: ("PIX", {"I15": 1, "I14": 0, "I13": 1, "I12": 0}),
    52: ("MWE", {"I15": 1, "I14": 0, "I13": 0, "I12": 1}),
    54: ("MRE", {"I15": 1, "I14": 0, "I13": 0, "I12": 0, "I0": 0}),
}
COLUMN = {name: x for x, (name, _) in PRODUCTS.items()}
DIRECT = ("SET", "CLR", "HALT", "SHR", "XOR", "OR", "AND", "SUB", "CE", "PIX", "MWE", "MRE")
FE_ROW, LONG_ROW, CE_ROW, ADD_ON_ROW, SHR_ROW = 15, 10, 10, 12, 17
LITERAL, PRODUCT, OUTPUT, IMM = ("light_blue_concrete", "yellow_concrete", "lime_concrete",
                                 "orange_concrete")


def literal_row(name, value):
    if name in TRUE_ROW:
        return TRUE_ROW[name] + (0 if value else 2)
    return {"I0": I0_ROW, "I1": I1_ROW}[name]


def taps(name, value):
    """Columns that need this literal."""
    return [x for x, (_, need) in PRODUCTS.items() if need.get(name) == value]


def last_tap(x):
    return max(literal_row(n, v) for n, v in PRODUCTS[x][1].items()) + 1


def row(g, z, start, stop, level, keep):
    """Literal row from x = start; level is the strength at start. Taps must stay dust."""
    step = 1 if stop > start else -1
    run_wire(g, [(x, 5, z) for x in range(start, stop + step, step)], "east" if step > 0 else "west",
             level, keep_dust=[(x, 5, z) for x in keep], block=LITERAL)


def climb(g, x, z, y):
    """Dust ladder from (x, y, z) to y = 5 on glass, which passes a signal up and not down."""
    for i in range(1, 6 - y):
        g.dust((x, y + i, z + i % 2), "glass")


def opcode(g):
    for name, x in FEED.items():
        # The first block carries the signal on and feeds the inverter of the LDI gate above it.
        g.solid((x, 1, 1), LITERAL)
        g.torch((x, 2, 1))
        g.solid((x, 3, 1), IMM)
        xz, z = ZONE[name], TRUE_ROW[name]
        if x == xz:
            low = [(x, 1, k) for k in range(2, 7)]
            run_wire(g, low, "south", 15, block=LITERAL)
            if name == "I14":
                climb(g, x, z, 1)
                level = 15 - 4 - 4
            else:
                g.dust((x, 2, 7), LITERAL)
                for k in range(8, z + 1):
                    g.dust((x, 3, k), LITERAL)
                climb(g, x, z, 3)
                level = 15 - 4 - 1 - (z - 7) - 2
        else:
            step = 1 if xz > x else -1
            for k in range(2, 10):
                g.dust((x, 1, k), LITERAL)
            g.dust((x + step, 1, 9), LITERAL)
            g.dust((xz, 1, 9), LITERAL)
            for k in range(10, z + 1):
                if k == 12:
                    g.repeater((xz, 1, k), "south", block=LITERAL)
                else:
                    g.dust((xz, 1, k), LITERAL)
            climb(g, xz, z, 1)
            level = 15 - (z - 13) - 4
        g.solid((xz, 4, z + 2), LITERAL)
        g.torch((xz, 5, z + 2))
        for value, first in ((1, level - 1), (0, 15)):
            need = taps(name, value)
            west, east = [t for t in need if t < xz], [t for t in need if t > xz]
            if west:
                row(g, literal_row(name, value), xz - 1, min(west), first, west)
            if east:
                row(g, literal_row(name, value), xz + 1, max(east), first, east)


def immediate_literals(g):
    """I1 for CLR, I0 for IN and SET, NOT I0 for MRE. Both climb over the immediate gates."""
    for bit, z in ((0, I0_ROW), (1, I1_ROW)):
        x = IMMEDIATE[bit]
        for i in range(4):
            g.dust((x, 2 + i, 1 + i), (IMM, "glass", "stone", "stone")[i])
        for k in range(5, z + 1):
            g.dust((x, 5, k), LITERAL)
        need = taps(f"I{bit}", 1)
        row(g, z, x + 1, max(need), 11 - (z - 4), need)
    turn = max(taps("I0", 1)) + 1
    g.solid((turn, 5, I0_ROW), LITERAL)
    g.wall_torch((turn + 1, 5, I0_ROW), "east")
    need = taps("I0", 0)
    row(g, I0_ROW, turn + 2, max(need), 15, need)


def products(g):
    for x, (name, need) in PRODUCTS.items():
        first = min(literal_row(n, v) for n, v in need.items()) + 1
        for z in range(first, last_tap(x) + 1):
            g.dust((x, 3, z), PRODUCT)
        for n, v in need.items():
            g.wall_torch((x, 4, literal_row(n, v) + 1), "south")
    # I8 comes in under the north end of JK: two inversions in one tower.
    x = COLUMN["JK"]
    for z in range(1, 6):
        g.dust((x, 1, z), LITERAL)
    g.solid((x, 1, 6), LITERAL)
    g.torch((x, 2, 6))
    g.solid((x, 3, 6), PRODUCT)
    for z in (7, 8):
        g.dust((x, 3, z), PRODUCT)


def outputs(g):
    for name in DIRECT:
        x = COLUMN[name]
        z = last_tap(x) + 1
        g.wall_torch((x, 2, z), "south")
        if name != "SHR":                        # which other products join further north
            for k in range(z, SOUTH):
                g.dust((x, 1, k), OUTPUT)

    def wire(cells, travel=None, level=None, **kw):
        if travel:
            return run_wire(g, cells, travel, level, block=OUTPUT, **kw)
        for c in cells:
            g.dust(c, OUTPUT)

    def tap(name, side, z):
        x = COLUMN[name]
        g.wall_torch((x + side, 2, z), "east" if side > 0 else "west")
        return x + side

    # RWE <- FE, both in one row; the repeater keeps RWE out of FE.
    z = FE_ROW
    fe = [tap(n, 1, z) for n in ("SHR", "XOR", "OR", "AND", "SUB", "CE", "PIX")]
    rwe = [tap(n, 1, z) for n in ("LOAD_OR_PIX",)]
    wire([(x, 1, z) for x in range(min(fe), max(fe) + 1)])
    g.repeater((min(fe) - 1, 1, z), "west", block=OUTPUT)
    wire([(x, 1, z) for x in range(min(rwe) - 1, min(fe) - 1)])
    wire([(min(rwe) - 1, 1, k) for k in range(z + 1, SOUTH)], "south", 6)
    # FE north, past the immediate gates
    run_wire(g, [(45, 1, k) for k in range(z - 1, 8, -1)], "north", 8, final=12, block=OUTPUT)
    wire([(45, 2, 8), (45, 3, 7), (45, 2, 6)])    # over the line of ADD_ON
    wire([(k, 1, 5) for k in range(45, 49)])
    wire([(48, 1, k) for k in range(1, 5)])
    # RWE <- LDI, from the enable line of the immediate gates
    wire([(36, 3, 5), (36, 2, 6), (36, 1, 7)])
    g.repeater((36, 1, 8), "south", block=OUTPUT)
    wire([(36, 1, 9), (36, 1, 10), *((35, 1, k) for k in range(10, z))])
    # LONG
    z = LONG_ROW
    long = [tap(n, -1, z) for n in ("PIX", "MWE", "MRE")]
    wire([(k, 1, z) for k in range(min(long), max(long) + 2)])
    wire([(54, 1, k) for k in range(1, z)])
    # ADD <- CE and ADD_ON, around the end of LONG
    add = tap("CE", -1, CE_ROW)
    wire([(add, 1, k) for k in range(CE_ROW, 6, -1)])
    first = tap("ADD_ON", 1, ADD_ON_ROW)
    wire([(k, 1, ADD_ON_ROW) for k in range(first, 44)])
    wire([(43, 1, k) for k in (11, 10, 8, 7)])
    g.repeater((43, 1, 9), "north", block=OUTPUT)
    wire([(k, 1, 7) for k in range(44, add)])
    wire([(k, 1, 8) for k in range(add + 1, 53)])
    run_wire(g, [(52, 1, k) for k in range(7, 0, -1)], "north", 3, block=OUTPUT,
             keep_dust=[(52, 1, 1)])
    # SHORT = NOT (FE or LONG); LONG comes over the line of ADD
    g.dust((49, 1, 2), OUTPUT)
    wire([(53, 2, 4), (52, 3, 4), (51, 2, 4), (50, 1, 4), (50, 1, 3)])
    g.solid((50, 1, 2), OUTPUT)
    g.wall_torch((50, 1, 1), "north")
    # SHR for LD and ST, whose address goes through the ALU
    x, z = COLUMN["SHR"], SHR_ROW
    far = [tap(n, -1, z) for n in ("MWE", "MRE")]
    level, _ = run_wire(g, [(k, 1, z) for k in range(max(far), x - 1, -1)], "west", block=OUTPUT,
                        keep_dust=[(k, 1, z) for k in (*far, x)])
    run_wire(g, [(x, 1, k) for k in range(z + 1, SOUTH)], "south", level - 1, block=OUTPUT,
             keep_dust=[(x, 1, last_tap(x) + 1)])


def immediate(g):
    # LDI: an OR of four inverted opcode bits, then a torch.
    first, last = LDI_FEED + 1, FEED["I15"] - 1
    g.wall_torch((last + 1, 3, 2), "south")      # I15 itself, inverted twice
    for x in range(first, last + 1):
        g.dust((x, 3, 2), IMM)
    g.solid((LDI_FEED, 3, 2), IMM)
    g.wall_torch((LDI_FEED, 3, 3), "south")
    gates = [x + 1 for x in IMMEDIATE.values()]
    blocked = {COLUMN["IN"], COLUMN["SET"]}      # their product lines end next to this wire
    g.dust((LDI_FEED, 3, 4), IMM)
    for x in range(LDI_FEED - 1, min(gates) - 1, -1):
        if x in blocked:
            g.repeater((x, 3, 4), "west", block=IMM)
        else:
            g.dust((x, 3, 4), IMM)
    run_wire(g, [(x, 3, 4) for x in range(LDI_FEED + 1, max(gates) + 1)], "east", 14,
             keep_dust=[(x, 3, 4) for x in (*gates, 36)], block=IMM)
    for x in IMMEDIATE.values():
        g.solid((x, 1, 1), IMM)
        g.wall_torch((x, 1, 2), "south")
        g.dust((x, 1, 3), IMM)
        g.dust((x + 1, 1, 3), IMM)
        g.wall_torch((x + 1, 2, 3), "north")
        g.solid((x + 2, 1, 3), IMM)
        g.wall_torch((x + 2, 1, 2), "north")
        g.dust((x + 2, 1, 1), IMM)


def ports():
    north_in = {**FEED, "I8": COLUMN["JK"], **{f"I{b}": x for b, x in IMMEDIATE.items()}}
    north_out = {"FE": 48, "SHORT": 50, "ADD": 52, "LONG": 54,
                 **{f"D{b}": x + 2 for b, x in IMMEDIATE.items()}}
    south_out = {n: COLUMN[n] for n in DIRECT} | {"RWE": COLUMN["LOAD_OR_PIX"]}
    inputs = {n: ((x, 1, 0), "south") for n, x in north_in.items()}
    out = {n: ((x, 1, 0), "north") for n, x in north_out.items()}
    out |= {n: ((x, 1, SOUTH), "south") for n, x in south_out.items()}
    return inputs, out


def decoder(g):
    opcode(g)
    immediate_literals(g)
    products(g)
    outputs(g)
    immediate(g)
