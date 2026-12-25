"""Key latches of the control module, west of the decoder.

One lane per key, 4 rows deep, flowing east at y = 1. In lane k:

    D  = KEY | D AND NOT Q | Q AND NOT cleared      a loop that keeps a press until Q has it
    Q  = D while the window is open                 a repeater locked from the side
    cleared = IN | JK AND no lower key pending

Because D already holds the value Q must take, the window after P2 is the only thing that times
a change: 2 rt wide, shorter than the way from one Q through the chain to the next D, so a JK
never clears two keys. RST opens the window and acts like IN; the lanes then empty themselves.

A chain T runs along the east end of the lanes: T0 = 1, T(k+1) = T(k) AND NOT Q(k). KP and KI
are differences of its links.

    y = 1  lanes and chain       y = 3  IN and window lines along z, read by hanging torches
    y = 5  Q and "JK clears me" back west over those lines
"""
from rsc.blocks import run_wire

ROWS = [14, 18, 22, 26]           # row of each key's lane, key 0 first
IN_LINE, OPEN_LINE, JK_LINE, CHAIN = 7, 11, 17, 18


def lane(g, k):
    m = ROWS[k]
    g.repeater((0, 1, m), "east")
    for x in (1, 2, 3):
        g.dust((x, 1, m))
    g.repeater((4, 1, m), "east")             # hold loop: this repeater and the comparator
    g.dust((5, 1, m))                         # D
    g.repeater((6, 1, m), "east")
    g.repeater((7, 1, m), "east")
    g.solid((8, 1, m))
    g.repeater((9, 1, m), "east")
    g.repeater((10, 1, m), "east")            # Q
    for x in range(11, 16):
        g.dust((x, 1, m))
    g.repeater((16, 1, m), "east")
    g.dust((17, 1, m))
    # back west: Q, unless JK or IN clears it
    g.dust((11, 1, m - 1))
    g.repeater((10, 1, m - 1), "west")
    g.dust((9, 1, m - 1))
    g.comparator((8, 1, m - 1), "west")
    g.dust((7, 1, m - 1))
    g.comparator((6, 1, m - 1), "west")
    g.dust((5, 1, m - 1))
    g.comparator((4, 1, m - 1), "west")
    g.dust((3, 1, m - 1))
    for x in (4, 6, 8):                       # their side inputs
        g.dust((x, 1, m - 2))
        g.solid((x + 1, 2, m - 2))
        g.wall_torch((x, 2, m - 2), "west")
    g.dust((5, 3, m - 2))
    g.dust((9, 3, m - 2))
    # lock of Q
    g.repeater((10, 1, m + 1), "north")
    g.dust((10, 1, m + 2))
    g.solid((11, 2, m + 2))
    g.wall_torch((10, 2, m + 2), "west")
    # Q to y = 5 and west, to cut the hold loop
    for i in range(1, 5):
        g.dust((15, 1 + i, m + i % 2), "glass")
    for x in range(14, 6, -1):
        if x == 12:
            g.repeater((x, 5, m), "west")
        else:
            g.dust((x, 5, m))
    for c in ((7, 5, m - 1), (7, 5, m - 2), (6, 5, m - 2)):
        g.dust(c)
    g.wall_torch((5, 4, m - 2), "west")


def clear_by_jk(g, k):
    """JK AND T(k), to the lane's comparator at x = 8. Key 0 has nothing below it."""
    z = ROWS[k] - 2
    if k == 0:
        g.wall_torch((JK_LINE - 1, 2, z), "west")
        g.dust((JK_LINE - 2, 2, z))
        for x in range(JK_LINE - 3, 9, -1):
            g.dust((x, 3, z))
        return
    g.dust((17, 1, z))
    g.comparator((16, 1, z), "west")
    g.dust((16, 1, z + 1))
    g.solid((17, 2, z + 1))
    g.wall_torch((16, 2, z + 1), "west")
    g.repeater((15, 1, z), "west")
    g.dust((14, 1, z))
    for i in range(3):
        g.dust((13, 1 + i, z + i % 2), "stone" if i == 0 else "glass")
    g.solid((13, 2, z + 2))                   # keeps the ladder off Q
    g.dust((12, 4, z))
    g.dust((11, 5, z))
    g.dust((10, 5, z))
    g.wall_torch((9, 4, z), "west")


def lines(g):
    first, last = ROWS[0], ROWS[-1]
    run_wire(g, [(IN_LINE, 3, z) for z in range(10, last - 1)], "south", 15,
             keep_dust=[(IN_LINE, 3, m - 2) for m in ROWS])
    for z in range(first + 2, last + 3):
        g.dust((OPEN_LINE, 3, z))
    run_wire(g, [(JK_LINE, 3, z) for z in range(first - 2, last)], "south", 6,
             keep_dust=[(JK_LINE, 3, m - 1) for m in ROWS] + [(JK_LINE, 3, first - 2)])


def chain(g):
    g.set((CHAIN, 1, ROWS[0] - 1), "redstone_torch", lit="true")
    g.floor((CHAIN, 1, ROWS[0] - 1))
    for k, m in enumerate(ROWS):
        g.comparator((CHAIN, 1, m), "south")
        for z in range(m + 1, m + 4 if k < 3 else m + 2):
            g.dust((CHAIN, 1, z))


def lanes(g):
    for k in range(4):
        lane(g, k)
        clear_by_jk(g, k)
    lines(g)
    chain(g)
