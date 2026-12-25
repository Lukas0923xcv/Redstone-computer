"""Program counter and branching. Run: python -m console.modules.pc.generate

There is no adder. PC + 1 inverts bit 0 and every bit above a run of ones, so a bit that does not
change simply stays in its next-PC latch, which already holds it. Per bit, flowing south:

    Q    = NOT (PC | TAKE)
    NEXT = Q | T & TAKE
    nc'  = nc | Q                    "some lower bit is 0", a lane running west from bit 0
    next-PC latch, locked while nc | NOT P1
    PC latch, locked while NOT P3

A branch makes every Q 0, which clears nc, which lets all bits load T. RST forces NEXT to 0 and
opens both latches. The nc lane climbs over glass once per bit: dust passes a level up over glass
but not down, which separates the bits without a repeater.

Four layers. y = 1 carries the bits and the branch inputs south, y = 3 carries lanes across them.
A lane is read by a torch that hangs off its support block, above the y = 1 dust (inverts), or
where it dips to y = 2 onto a y = 1 block (does not invert). It is driven by a torch under its
support block, or by a powered block under a dip.

    rows 0..14   branch logic: NOR lanes a, d, c, b, their OR, and TN = NOT TAKE
    rows 16..27  the seven bits, 5 wide
"""
from pathlib import Path
from types import SimpleNamespace

from rsc.blocks import Grid
from rsc.sim import Sim

BITS = 7
COLUMN = [32 - 5 * i for i in range(BITS)]   # x of the latches of each bit
LAST = 27                                    # row of the south ports
JMP_JK, BZ, BC, BN = 2, 5, 8, 11             # rows of the four branch conditions
KEY_GATE, NOT_TAKE = 3, 14
TAKE, P1, CARRY, NTAKE, P3 = 16, 18, 21, 24, 26
RSTX, TK2X, LANE_END = 38, 40, 35
KEY_BITS = {3: ("KI0", 1), 4: ("KI1", -1)}   # target bit: its key input, side it comes from


def target_x(i):
    """Ports need an even x, so an odd column uses the one west of it."""
    return COLUMN[i] - COLUMN[i] % 2


def lane(g, z, start, stop, dips=(), repeaters=(), glass=()):
    """A wire at y = 3 from x = start to x = stop, at y = 2 where it dips."""
    step = 1 if stop > start else -1
    for x in range(start, stop + step, step):
        if x in repeaters:
            g.repeater((x, 3, z), "east" if step > 0 else "west")
        elif x in dips:
            g.dust((x, 2, z))
        else:
            g.dust((x, 3, z), "glass" if x in glass else "stone")


def column(g, x, start, plan, step=1):
    """Cells along z at y = 1: d dust, r repeater, b block, t torch on the block before it."""
    travel = "south" if step > 0 else "north"
    for n, kind in enumerate(plan):
        cell = (x, 1, start + step * n)
        if kind == "d":
            g.dust(cell)
        elif kind == "r":
            g.repeater(cell, travel)
        elif kind == "b":
            g.solid(cell)
        elif kind == "t":
            g.wall_torch(cell, travel)


def branch_logic(g):
    # Each line is one input going south. Under a lane, t adds the inverse of what came before it
    # and a powered block under a dip adds the value itself.
    #              row 1  2  3  4  5  6  7  8  9 10 11 12 13 14
    for x, plan in {20: "r  b  d  b  t  d  r  b  d  r  b",             # I14
                    24: "b  t  d  d  d  d  b  t  d  b  t",             # I13
                    28: "b  t  d  b  t  d  b  t",                      # I12
                    30: "d  d  d  d  d  d  b  t  d  b  t",             # C
                    34: "d  d  d  b  t",                               # Z
                    8:  "d  d  d  d  d  d  d  d  d  r  b  d  b  t",    # KP
                    4:  "d  d  d  d  d  d  d  d  d  d  d  d  b  t"}.items():  # I15
        column(g, x, 1, plan.split())
    lane(g, JMP_JK, 20, LANE_END, dips=[20], repeaters=[22])
    lane(g, BZ, 20, LANE_END, repeaters=[22])
    lane(g, BC, 20, LANE_END, dips=[20], repeaters=[22])
    lane(g, BN, 8, LANE_END, dips=[8, 20], repeaters=[22])
    for x, z in ((20, JMP_JK), (20, BC), (8, BN)):
        g.solid((x, 2, z + 1))               # keeps the dip off the dust south of it
    # Each lane is 0 if its branch is taken. Their inverses meet on one line.
    for z in (JMP_JK, BZ, BC, BN):
        g.wall_torch((LANE_END + 1, 2, z), "east")
    column(g, LANE_END + 1, JMP_JK, "d" * 11 + "bt")

    # I8: opens the gates from the key number into the target, and stops JK without a key.
    g.dust((14, 1, 1))
    g.dust((14, 2, 2))
    lane(g, KEY_GATE, 17, 10)
    for i, (_, side) in KEY_BITS.items():
        x = target_x(i)
        g.solid((x, 1, 1))
        g.comparator((x + side, 1, 1), "west" if side > 0 else "east")
        g.dust((x + 2 * side, 1, 1))
        g.dust((x + side, 1, 2))
        g.wall_torch((x + side, 2, 2), "north")
    g.wall_torch((10, 2, KEY_GATE + 1), "south")
    column(g, 10, KEY_GATE + 1, "d" * 10)
    g.dust((9, 1, 13))

    # TN = NOT TAKE | NOT I15 | I8 & NOT KP
    lane(g, NOT_TAKE, 4, TK2X, repeaters=[18, 32])


def take_lanes(g):
    """TAKE and its inverse, both 0 while RST = 1. RST acts late on them, so that both latches
    have closed again before NEXT can change."""
    g.dust((RSTX, 3, NOT_TAKE + 1))
    g.solid((RSTX, 3, TAKE))
    g.repeater((RSTX, 3, TAKE + 1), "north", delay=4)
    g.wall_torch((RSTX - 1, 3, TAKE), "west")
    lane(g, TAKE, RSTX - 2, COLUMN[-1], repeaters=[23, 8])

    g.wall_torch((TK2X, 2, NOT_TAKE + 1), "south")
    column(g, TK2X, NOT_TAKE + 1, "d" * 9 + "b")
    g.torch((TK2X, 2, NTAKE))
    g.solid((TK2X, 3, NTAKE))
    g.repeater((RSTX + 1, 1, NTAKE), "east", delay=4)
    lane(g, NTAKE, TK2X - 1, COLUMN[-1] - 1, repeaters=[27, 13])


def strobe_lanes(g):
    feeds = [a + 2 for a in COLUMN]
    column(g, 36, P3, "d" * 7, step=-1)
    g.dust((36, 2, P1 + 1))
    lane(g, P1, 36, feeds[-1], dips=feeds, repeaters=[31, 16])
    # P3 comes in under the lane, close to the middle, so that one repeater is enough.
    g.solid((COLUMN[1] + 1, 1, P3))
    lane(g, P3, 35, feeds[-1] + 1, dips=[COLUMN[1] + 1], repeaters=[20])

    column(g, RSTX, P3, "d" * 7, step=-1)
    g.dust((RSTX, 2, P1 + 1))
    g.dust((RSTX, 3, P1))
    g.repeater((RSTX - 1, 1, P1 + 4), "west")
    g.repeater((RSTX + 1, 1, P3), "east")
    g.solid((RSTX + 2, 1, P3))
    lane(g, P3, RSTX + 2, 36, dips=[RSTX + 2], repeaters=[36])


def bit_slice(g, i):
    a, t = COLUMN[i], target_x(i)
    # target, from the port to NEXT
    column(g, t, 1, "br" + "d" * 11 + "bt" if i in KEY_BITS else "d" * 13 + "bt")
    g.dust((t, 1, 16))
    column(g, a, 16, "ddbtd")
    g.wall_torch((a, 2, TAKE + 1), "south")
    g.dust((a - 1, 1, 20))
    # latches: next PC in row 21, PC in row 25, then the block that feeds port, lane and loop
    column(g, a, 21, "rdrrrb")
    for z in (CARRY, P3 - 1):
        g.repeater((a + 1, 1, z), "west")
    # PC back north, joined by TAKE
    g.dust((a - 1, 1, 26))
    column(g, a - 1, 25, "rddbt", step=-1)
    g.wall_torch((a - 1, 2, NTAKE - 1), "north")
    # lock of the next-PC latch: NOT P1 from the north, nc from above
    column(g, a + 2, P1, "btdb")
    g.solid((a + 2, 2, CARRY - 1))
    # lock of the PC latch
    g.dust((a + 2, 1, P3 - 1))
    if i < BITS - 1:
        g.wall_torch((a + 2, 2, P3 - 1), "north")
    else:                                    # one cell nearer, the lane is at its end here
        g.dust((a + 3, 1, P3 - 1))
        g.wall_torch((a + 3, 2, P3 - 1), "north")


def ports():
    north = {"I15": 4, "KP": 8, "KI1": 10, "I8": 14, "KI0": 18, "I14": 20, "I13": 24, "I12": 28,
             "C": 30, "Z": 34, **{f"I{i}": target_x(i) for i in range(BITS)}}
    south = {"P3": COLUMN[1] + 1, "P1": 36, "RST": RSTX}
    inputs = {n: ((x, 1, 0), "south") for n, x in north.items()}
    inputs |= {n: ((x, 1, LAST), "north") for n, x in south.items()}
    outputs = {f"PC{i}": ((target_x(i), 1, LAST), "south") for i in range(BITS)}
    return inputs, outputs


def build():
    """(grid, input ports, output ports); ports are {name: (cell, travel direction)}."""
    g = Grid()
    inputs, outputs = ports()
    for cell, travel in [*inputs.values(), *outputs.values()]:
        g.repeater(cell, travel)
    branch_logic(g)
    take_lanes(g)
    strobe_lanes(g)
    for i in range(BITS):
        bit_slice(g, i)
    lane(g, CARRY, COLUMN[0] - 1, COLUMN[-1] + 2, dips=[a + 2 for a in COLUMN],
         repeaters=[COLUMN[3]], glass=[a + 1 for a in COLUMN])
    for x in (0, TK2X + 1):                  # the outer columns hold nothing that works
        g.solid((x, 0, P3))
    # Placed locked and empty, so that the module comes up with PC = 0.
    p = probes()
    for latch, lock in ((p.next_latch, p.next_lock), (p.pc_latch, p.pc_lock)):
        for c in latch:
            g.cells[c][1]["locked"] = "true"
        for c in lock:
            g.cells[c][1]["powered"] = "true"
    return g, inputs, outputs


def probes():
    """Cells inside the module that the tests watch."""
    def row(dx, z):
        return [(a + dx, 1, z) for a in COLUMN]
    return SimpleNamespace(next_latch=row(0, CARRY), next_lock=row(1, CARRY), next_input=row(0, 20),
                           pc_latch=row(0, P3 - 1), pc_lock=row(1, P3 - 1), pc_input=row(0, P3 - 2))


def at_rest():
    with Sim(build()[0]) as sim:
        return sim.settled_grid()


if __name__ == "__main__":
    grid = at_rest()
    path = Path(__file__).with_name("pc.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
