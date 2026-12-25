"""Everything between the north face and the array: write latch, choice of M or W, reset of the data.

One bit needs a slice of 6 columns and 5 rows, x relative to the bit's data line. D enters at
x-2, W leaves at x+0, M enters at x+2:

    latch (x-1, row 1) -> block under a torch (NOT W, y 2) -> block (y 3) -> dust on y 4 -> gate
    block, on which the MRE line lies (y 5) -> torch = W AND NOT MRE -> dust shared with M (y 3)
    -> torch = the inverted data for the cells -> the first copy's data line, and up a stair to
    the second copy's.

Lines along x: NOT P1 (y 1, row 3) feeds the lock of every latch, MRE (y 5, row 2), and
NOT RST (y 8, row 5), whose torches force the data lines to 1, which stores 0.
"""
from .array import BITS, TILE, column, line

DEPTH = 5
STAIR = ((0, 1, 5), (-1, 2, 5), (-2, 3, 5), (-2, 4, 4), (-1, 5, 4), (0, 5, 4), (0, 5, 5))
RESET = 11                       # column where NOT RST runs south above the array
LEVELS = (15 - len(STAIR), 14 - len(STAIR))     # on the first cells of the two data lines


def data_x(x0, bit):
    return x0 + column(TILE * bit)


def slice_(g, x, ins, outs, bit):
    def at(dx, y, z):
        return x + dx, y, z

    for name, dx, way, table in (("D", -2, "south", ins), ("W", 0, "north", outs), ("M", 2, "south", ins)):
        g.repeater(at(dx, 1, 0), way)
        table[f"{name}{bit}"] = at(dx, 1, 0), way
    g.dust(at(-2, 1, 1))
    g.repeater(at(-1, 1, 1), "east")            # write latch
    g.repeater(at(-1, 1, 2), "north")           # its lock
    g.solid(at(0, 1, 1))
    g.torch(at(0, 2, 1))
    g.solid(at(0, 3, 1))
    g.dust(at(0, 4, 1))
    g.solid(at(0, 5, 1))                        # keeps NOT W off the MRE line
    g.solid(at(0, 4, 2))                        # gate block
    g.wall_torch(at(0, 4, 3), "south")
    for c in ((2, 1, 1), (2, 2, 2), (2, 3, 3), (1, 3, 3), (0, 3, 3), (0, 3, 4)):
        g.dust(at(*c))
    g.wall_torch(at(0, 2, 5), "south")
    for c in STAIR:
        g.dust(at(*c))


def north(g, x0, z0):
    """z0: first row of the array. Returns the input and output ports, and the dust where
    NOT RST leaves to the south with its strength."""
    ins, outs = {}, {}
    for b in BITS:
        slice_(g, data_x(x0, b), ins, outs, b)
    first, last = data_x(x0, 0), data_x(x0, 7)

    def add_in(name, x):
        g.repeater((x, 1, 0), "south")
        ins[name] = (x, 1, 0), "south"

    middle = data_x(x0, 3) + 4
    add_in("P1", middle)
    g.dust((middle, 1, 1))
    g.solid((middle, 1, 2))
    g.wall_torch((middle, 1, 3), "south")
    g.floor((middle, 1, 3))
    rear = {(data_x(x0, b) - 1, 1, 3) for b in BITS}
    line(g, [(x, 1, 3) for x in range(middle - 1, first - 2, -1)], "west", 15, rear)
    line(g, [(x, 1, 3) for x in range(middle + 1, last)], "east", 15, rear)

    # MRE climbs at the east end, then a line runs west over all gate blocks.
    add_in("MRE", last + 4)
    climb(g, ((last + 4, 1, 1), (last + 4, 2, 2), (last + 4, 3, 1), (last + 3, 4, 1),
              (last + 2, 4, 1), (last + 1, 5, 1), (last, 6, 1)), {(last + 4, 2, 1)})
    line(g, [(c, 5, 2) for c in range(last, first - 1, -1)], "west", 8,
         {(data_x(x0, b), 5, 2) for b in BITS})

    # Reset: a torch makes NOT RST.
    add_in("RST", middle + 2)
    x = middle + 1
    climb(g, ((x + 1, 1, 1), (x + 1, 2, 2)), ())
    g.solid((x + 1, 2, 3))
    g.wall_torch((x + 1, 2, 4), "south")
    g.solid((x + 1, 3, 4))
    climb(g, ((x + 1, 4, 4), (x, 5, 4), (x - 1, 6, 4), (x - 1, 7, 3), (x, 8, 3), (x, 8, 4),
              (x, 8, 5)), ())
    for c in range(1, 5):
        g.repeater((x - c, 8, 5), "west", 4)
        g.repeater((x + c, 8, 5), "east", 4)
    line(g, [(c, 8, 5) for c in range(x - 5, first - 1, -1)], "west", 15,
         {(data_x(x0, b), 8, 5) for b in BITS})
    line(g, [(c, 8, 5) for c in range(x + 5, last + 1)], "east", 15,
         {(data_x(x0, b), 8, 5) for b in BITS})
    for b in BITS:
        g.wall_torch((data_x(x0, b), 7, 6), "south")
    g.solid((x, 9, 7))                          # keeps the climb off the read line of r1
    g.dust((x, 9, 6))
    end = x0 + RESET
    levels = line(g, [(c, 10, 6) for c in range(x - 1, end - 1, -1)], "west", 7, {(end, 10, 6)}, end=6)
    return ins, outs, ((end, 10, 6), levels[-1])


def climb(g, cells, glass):
    """Dust cells; the ones over `glass` pass above a lower cell and only carry a signal up."""
    for x, y, z in cells:
        g.dust((x, y, z), "glass" if (x, y - 1, z) in glass else "stone")
