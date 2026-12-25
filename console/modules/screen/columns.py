"""Everything that is repeated for each of the 16 columns, underneath the array.

All lines run along x and are stacked two levels apart in four planes:

    z -2   read lines Gk, levels 1..15: pixel k or k + 8 of the selected row, if its column matches
    z  3   data lines Hk (low = write a 1), levels 1..11
    z  8   data lines H6, H7 and three address lines
    z 13   five address lines, and the write strobe on top

Column c listens to the four address lines that are 1 when its number is not the wanted one:
U = 1 means "not this column". Address lines Xj and XNj are bit j and its complement. Both 0:
any value will do. Both 1: no column at all.

    G = NOT(R or U)          read helix R from the array, continued downwards
    T = NOT(STR and not U)   riser T of the array, 0 opens the latch
    D = NOT(H)               riser D of the array
"""
from rsc.blocks import run_wire

READ = -2
READ_LEVEL = {k: 2 * k + 1 for k in range(8)}
DATA = {k: (3, 2 * k + 1) for k in range(6)} | {6: (8, 8), 7: (8, 10)}
ADDRESS = {("X0", 0): (13, 1), ("X0", 1): (13, 3), ("X3", 0): (13, 5),
           ("X3", 1): (13, 7), ("X1", 0): (13, 9),
           ("X1", 1): (8, 2), ("X2", 0): (8, 4), ("X2", 1): (8, 6)}
# ADDRESS[bit, v]: the line that is 1 when the bit is v, so columns with the other value listen
STROBE = (13, 14)


def build(g, a, west, read_taps):
    """west: x where the lines from the control logic begin. a: the Array above. read_taps: x where
    each read line is tapped."""
    assert a.y0 == 16
    taps = {}
    for c in range(16):
        x0, x1, x2 = (a.x(c, k) for k in range(3))
        match(g, x0, x1, x2)
        read(g, x1, x2, c % 8)
        z, y = DATA[c % 8]
        taps.setdefault((z, y), []).append(x0)
        data(g, x0, z, y)
        for (bit, v), (z, y) in ADDRESS.items():
            if c >> int(bit[1]) & 1 != v:
                taps.setdefault((z, y), []).append(x1)
                if z == 8:
                    g.repeater((x1, y, 9), "south")
                else:
                    g.repeater((x1, y, 12), "north")
        taps.setdefault(STROBE, []).append(x0)
        g.wall_torch((x0, STROBE[1] - 1, 12), "north")
        g.dust((x0, STROBE[1] - 1, 11))
    for (z, y), xs in taps.items():
        run_wire(g, [(x, y, z) for x in range(west, max(xs) + 1)], "east", 15,
                 keep_dust=[(x, y, z) for x in xs])
    for k, y in READ_LEVEL.items():
        xs = [a.x(c, 1 if k % 2 else 2) for c in (k, k + 8)]
        end, tap = a.x(15, 2), read_taps[k]
        stop = end if tap < xs[1] else tap      # renewed right behind the tap
        run_wire(g, [(x, y, READ) for x in range(xs[0], stop + 1)], "east", None,
                 sources=dict.fromkeys([(x, y, READ) for x in xs], 14 + k % 2),
                 keep_dust=[(tap, y, READ)], final=2)
        if stop < end:
            g.repeater((stop + 1, y, READ), "east")
            run_wire(g, [(x, y, READ) for x in range(stop + 2, end + 1)], "east", 15, final=2)
    return {"address": ADDRESS, "data": DATA, "strobe": STROBE}


def match(g, x0, x1, x2):
    """Riser U, its way north to the read helix, and T."""
    for y in range(1, 12):
        g.dust((x1, y, 10 + y % 2), "glass")
    g.solid((x1, 11, 12))
    g.torch((x1, 12, 12))
    g.solid((x1, 13, 12))
    g.comparator((x1, 13, 11), "north")      # not U, minus not STR
    g.solid((x1, 13, 10))
    g.torch((x1, 14, 10))
    g.solid((x1, 15, 10))                    # carries riser T
    g.dust((x2, 11, 10))
    g.dust((x2, 12, 9))
    g.repeater((x2, 12, 8), "north")
    g.dust((x2, 12, 7))
    g.repeater((x2, 12, 6), "north")
    g.repeater((x2, 12, 5), "north")
    g.dust((x2, 12, 4))
    g.dust((x2, 13, 3))
    g.dust((x1, 13, 3))
    g.repeater((x1, 13, 2), "north")


def read(g, x1, x2, k):
    g.repeater((x1, 16, 1), "north")
    corners = [(x1, 0), (x2, 0), (x2, 1), (x1, 1)]
    for i, y in enumerate(range(16, 2, -1)):
        x, z = corners[i % 4]
        g.dust((x, y, z))
    y = READ_LEVEL[k]
    if k % 2:
        g.wall_torch((x1, y, -1), "north")
    else:
        g.wall_torch((x2, y + 1, -1), "north")
        g.dust((x2, y, -1))


def data(g, x0, z, y):
    if z == 3:
        g.repeater((x0, y, 4), "south")
    else:
        g.repeater((x0, y, 7), "north")
    for v in range(y, 15):
        g.dust((x0, v, 6 - v % 2), "glass")
    g.solid((x0, 14, 7))
    g.wall_torch((x0, 14, 8), "south")
    g.solid((x0, 15, 8))                     # carries riser D
