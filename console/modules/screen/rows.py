"""Row decoder, west of the array: line S of a row is the OR of the four row address lines
that are 1 when the row is not the wanted one.

Each address line is a riser (x = 1 or 5) next to the lines S, which first run along z at x = 3.
Yj and YNj are bit j of the row number and its complement; both 0 selects, both 1 excludes.
"""
from rsc.blocks import OPPOSITE

S_PLANE = 5
# (bit, v): x and z of the riser that is 1 when the bit is v
RISERS = {("Y0", 0): (1, -15), ("Y0", 1): (1, -11), ("Y1", 0): (1, -7), ("Y1", 1): (1, -3),
          ("Y2", 0): (1, 1), ("Y2", 1): (5, -14), ("Y3", 0): (5, -10), ("Y3", 1): (5, -6)}
RENEW = -5      # z of the repeater in the lines S


def build(g, a):
    """Returns {(bit, v): (dust cell that drives the riser, direction)}."""
    inputs = {}
    low, high = min(z for _, z in RISERS.values()), max(z for _, z in RISERS.values())
    for row in range(16):
        y = a.y(row) + 1
        zs = [z for (bit, v), (x, z) in RISERS.items() if row >> int(bit[1]) & 1 != v]
        for z in range(min(zs + [S_PLANE]), max(zs + [S_PLANE]) + 1):
            if z == RENEW and z > min(zs):
                g.repeater((3, y, z), "south")
            else:
                g.dust((3, y, z))
        for (bit, v), (x, z) in RISERS.items():
            if row >> int(bit[1]) & 1 != v:
                g.repeater((2 if x == 1 else 4, y, z), "east" if x == 1 else "west")
        g.repeater((4, y, S_PLANE), "east")
        g.dust((5, y, S_PLANE))
        g.dust((6, y, S_PLANE))
    for (bit, v), (x, z) in RISERS.items():
        rows = [r for r in range(16) if r >> int(bit[1]) & 1 != v]
        way = "north" if x == 5 and z > S_PLANE else "south"
        d = 1 if way == "north" else -1
        y = a.y(15)
        g.solid((x, y, z))
        riser(g, x, z, a.y(15) + 1, a.y(min(rows)) + 1, a.y(8) + 1)
        g.repeater((x, y, z + d), way)
        g.dust((x, y, z + 2 * d))
        inputs[bit, v] = ((x, y, z + 2 * d), OPPOSITE[way])
    return inputs


def riser(g, x, z, y0, y1, boost):
    """Staircase in z and z + 1 from y0 to y1, renewed by two torches above level `boost`."""
    def zigzag(low, high):
        for y in range(low, high + 1):
            g.dust((x, y, z + (y - y0) % 2), "glass")
    if y1 <= boost:
        return zigzag(y0, y1)
    zigzag(y0, boost)
    booster(g, x, z, 1, boost)
    zigzag(boost + 2, y1)


def booster(g, x, z, d, y):
    """Renews a staircase whose dust is at z on level y and at z + d on y - 1. Two torches."""
    g.solid((x, y - 1, z + 2 * d))
    g.torch((x, y, z + 2 * d))
    g.solid((x, y + 1, z + 2 * d))
    g.wall_torch((x, y + 1, z + d), {1: "north", -1: "south"}[d])
    g.solid((x, y + 2, z + d))
