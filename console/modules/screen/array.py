"""The 16 x 16 storage cells with their lamps: 3 blocks wide and 2 high per pixel.

One cell, seen from above at the level y of its row (north is up, x0..x2 from the west):

    z      x0            x1              x2
    1, 2                 read helix R (x1 and x2), carries NOT pixel of the selected row down
    3                    link to R       link to R
    4                                    torch: NOT(S or pixel)
    5      line S, dust at y+1 on blocks at y, 0 = row selected
    6                    lock <- S       dust: pixel to the block under S
    7      block <- D    latch, east     block, strongly powered by the pixel
    8, 9   riser D       lock <- T       pixel to the lamp
    10,11                riser T         pixel to the lamp
    12     (repeaters of the risers)     pixel to the lamp
    13                                   dust: powers the middle one of three lamps
    14     lamps (x1..x3)

The latch holds while S = 1 or T = 1. Dust on a block powers it weakly, which other dust does
not see, so the pixel passes under S on its way north. Risers are glass staircases (signals only
climb), R is a stone helix (signals come down).
"""
WIDE, HIGH, N = 3, 2, 16
HALF = 8                             # rows per section of the risers and helices


class Array:
    def __init__(self, g, x0, y0):
        """x0: west end, y0: dust level of the bottom row (odd)."""
        self.g, self.x0, self.y0 = g, x0, y0

    def x(self, col, k=0):
        return self.x0 + WIDE * col + k

    def y(self, row):
        return self.y0 + HIGH * (N - 1 - row)

    def lamps(self, col, row):
        x, y = self.x(col), self.y(row)
        return [(x + 1, y, 14), (x + 2, y, 14), (x + 3, y, 14)]

    def latch(self, col, row):
        return (self.x(col, 1), self.y(row), 7)

    def build(self):
        for row in range(N):
            for col in range(N):
                self.cell(col, row)
        for col in range(N):
            self.riser_d(col)
            self.riser_t(col)
            self.helix(col)

    def cell(self, col, row):
        g, y = self.g, self.y(row)
        x0, x1, x2 = (self.x(col, k) for k in range(3))
        for x in (x0, x1, x2):
            if x == x0 and col % 5 == 4:
                g.repeater((x, y + 1, 5), "east")
            else:
                g.dust((x, y + 1, 5))
        g.wall_torch((x2, y, 4), "north")
        g.repeater((x1, y, 6), "south")
        g.dust((x2, y, 6))
        g.solid((x2, y + 1, 6))          # keeps this dust apart from S
        g.solid((x0, y, 7))
        g.repeater((x1, y, 7), "east")
        g.solid((x2, y, 7))
        g.repeater((x1, y, 8), "north")
        g.repeater((x1, y, 9), "north")
        g.repeater((x2, y, 8), "south")
        g.solid((x2, y, 9))
        g.repeater((x2, y, 10), "south")
        g.solid((x2, y, 11))
        g.repeater((x2, y, 12), "south")
        g.dust((x2, y, 13))
        for c in self.lamps(col, row):
            g.set(c, "redstone_lamp", lit="false")
        for x in (x1, x2, x2 + 1):
            g.solid((x, y - 1, 14), "black_concrete")

    def zigzag(self, x, z, y, top):
        """Dust climbing from (x, y, z) to `top`, on z at the row levels and on z + 1 between."""
        for v in range(y, top + 1):
            up = (v - y) % 2
            self.g.dust((x, v, z + up), "glass")

    def riser_d(self, col):
        g, x = self.g, self.x(col)
        y = self.y(HALF)                 # last row of the lower section
        self.zigzag(x, 8, self.y0, y)
        g.solid((x, y - 1, 10))
        g.repeater((x, y - 1, 11), "south")
        g.solid((x, y - 1, 12))
        g.torch((x, y, 12))
        g.solid((x, y + 1, 12))
        g.torch((x, y + 2, 12))
        g.repeater((x, y + 2, 11), "north")
        g.repeater((x, y + 2, 10), "north")
        g.solid((x, y + 2, 9))
        self.zigzag(x, 8, y + 2, self.y(0))

    def riser_t(self, col):
        g, x = self.g, self.x(col, 1)
        y = self.y(HALF)
        self.zigzag(x, 10, self.y0, y)
        g.solid((x, y - 1, 12))
        g.torch((x, y, 12))
        g.solid((x, y + 1, 12))
        g.wall_torch((x, y + 1, 11), "north")
        g.solid((x, y + 2, 11))
        self.zigzag(x, 10, y + 2, self.y(0))

    def helix(self, col):
        """R turns once per two rows. Even rows join below their level at x2, odd ones at x1."""
        g, x1, x2 = self.g, self.x(col, 1), self.x(col, 2)
        for row in range(N):
            g.dust((x2, self.y(row), 3))
            if row % 2:
                g.dust((x1, self.y(row), 3))
        corners = [(x2, 2), (x1, 2), (x1, 1), (x2, 1)]     # order on the way down
        for low in (0, HALF):
            top, bottom = self.y(low) - 1, self.y(low + HALF - 1)
            for k, v in enumerate(range(top, bottom - 1, -1)):
                g.dust((corners[k % 4][0], v, corners[k % 4][1]))
        # Two torches renew the signal between the sections.
        y = self.y(HALF - 1)
        g.wall_torch((x1, y - 1, 1), "north")
        g.dust((x1, y - 2, 1))
        g.wall_torch((x2, y - 3, 1), "east")

    def r_end(self, col):
        """Last dust of R, at level 1 or more."""
        return (self.x(col, 1), self.y0, 2)
