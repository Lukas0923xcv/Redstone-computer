"""The pieces of the clock. All of them are drawn for a signal that travels east.

Net names: st START, run RUN, j pulse entering the loop, q2 the same pulse behind the stop
gate, np its inverse, sh SHORT, ha HALT, lg LONG, p1 p2 p3 the pulses one tick before their
ports, stop STOP, rst RST. The other nets are the ends of delay lines.
"""
from .layout import Part


def start():
    """One 5 rt pulse on j, 3 rt after START rises, if RUN is 0.

    The comparator gives START AND NOT (START 4 rt ago) AND NOT RUN. Gaps in START shorter than
    4 rt (a button held down pops up briefly) disappear in the 4 rt repeater. RUN may fall
    while START rises and cut the pulse short: RUN only falls when HALT or STOP is on, and then
    the gates drop whatever comes.
    """
    p = Part()
    p.dust("st", (0, 1))
    p.dust("run", (2, 0))
    p.repeater(2, 1, "south")
    p.repeater(0, 2, "south")
    p.dust("a", (0, 3), (1, 3), (1, 2), (1, 4), (2, 4))
    p.repeater(2, 3, "north", 4)
    p.comparator(2, 2, "east")
    p.dust("b", (3, 2), (3, 3))
    p.repeater(4, 2, "east", 1)              # 4 rt wide becomes 5
    p.repeater(4, 3, "east", 2)
    p.dust("j", (5, 2), (5, 3))
    return p


def stop_gate():
    """Lets the pulse j through unless STOP is on, and samples RUN = NOT (STOP or HALT).

    The STOP repeater is locked from 1 to 10 rt after j rises, so the gate, the RUN latch and
    the two gates behind it all see the same value however late RESET was pressed.
    """
    p = Part()
    p.dust("stop", (-1, 0))
    p.repeater(0, 0, "east")                 # STOP, sampled
    p.dust("s", (1, 0), (1, -1))
    p.dust("j", (0, 2), (1, 2), (2, 2), (-2, -2))
    p.repeater(0, 1, "north")                # lock from j + 1 to j + 6
    p.repeater(0, -1, "south", 2)            # lock from j + 5 to j + 10
    p.repeater(2, 1, "north")
    p.comparator(2, 0, "north")              # j AND NOT STOP
    p.repeater(2, -1, "north")
    p.repeater(-1, -2, "east", 3)
    p.inverter(0, -2, "north")               # RUN latch closed while this is 1
    p.dust("lock", (-1, -3), (-1, -4))
    p.repeater(0, -4, "east")
    p.inverter(1, -2, "north")               # NOT (STOP or HALT)
    p.dust("ha", (1, -2, 1))                 # HALT enters from above
    p.solid((1, 1, -1))                      # keeps HALT and the STOP dust below apart
    p.repeater(1, -4, "north")               # RUN latch
    p.dust("run", (1, -5))
    p.inverter(2, -2, "east")
    p.dust("np", (4, -2))
    p.repeater(2, -3, "north", 2)
    p.dust("q2", (2, -4))
    return p


def short_gate():
    """P1 = SHORT AND NOT HALT AND pulse. Written as SHORT minus the other two."""
    p = Part()
    p.dust("sh", (-1, 0))
    p.dust("np", (0, -1))
    p.dust("ha", (0, 1))
    p.comparator(0, 0, "east")
    p.dust("p1", (1, 0))
    return p


def normal_gate():
    """Pulse AND NOT SHORT, into the extra delay."""
    p = Part()
    p.dust("q2", (-1, 0))
    p.repeater(0, -1, "south")
    p.dust("sh", (0, -2))
    p.comparator(0, 0, "east")
    p.dust("l2i", (1, 0))
    return p


def long_gate():
    """P2 = pulse AND NOT LONG; pulse AND LONG goes into the extra delay."""
    p = Part()
    p.dust("l3o", (0, 0))
    p.comparator(1, 0, "east")
    p.repeater(1, 1, "north")
    p.dust("lg", (1, 2), (-4, -2))
    p.dust("p2", (2, 0))
    p.comparator(0, -1, "north")
    p.dust("l4i", (0, -2))
    p.repeater(-1, -1, "east")
    p.repeater(-3, -2, "east")
    p.inverter(-2, -2, "south")
    return p


def spread(total, places):
    """Delays 1..4 for `places` repeaters that add up to `total`."""
    if not places <= total <= 4 * places:
        raise ValueError(f"{total} rt do not fit {places} repeaters")
    return [total // places + (i < total % places) for i in range(places)]


def hairpin(a, b, delay, k):
    """Delay line from net a to net b: k repeaters out, k + 1 back."""
    p, d = Part(), spread(delay, 2 * k + 1)
    p.dust(a, (0, 0))
    for i in range(k):
        p.repeater(i + 1, 0, "east", d[i])
    p.dust(a + b, (k + 1, 0), (k + 1, 1))
    for i in range(k + 1):
        p.repeater(k - i, 1, "west", d[k + i])
    p.dust(b, (-1, 1))
    return p


STRETCH = (10, 19, 35)     # each one ORed with the undelayed signal: 10 rt become 71
RST_WIDTH = 10 + sum(d - 1 for d in STRETCH)
ROWS = 6                   # of the long line, even


def reset(delay, r=11):
    """RESET to RST and STOP, one long shift of a widened pulse, without any latch.

    A = RESET widened to 71 rt. RST = A, `delay` later. STOP = A or any of its later copies, so
    it lasts from RESET until 8 rt after RST. Pressing RESET again just adds to both.
    r is the column of the eastern turns.
    """
    p = Part()
    p.dust("r0", (1, 0), (1, 1))
    turn = 5
    for i, d in enumerate(spread(STRETCH[0], 3)):
        p.repeater(2 + i, 1, "east", d)
    p.repeater(2, 0, "east")
    p.dust("r1", (3, 0), (4, 0), (turn, 0), (turn, 1))
    places = r - turn - 1
    for i, d in enumerate(spread(STRETCH[1], places)):
        p.repeater(turn + 1 + i, 1, "east", d)
    p.repeater(turn + 1, 0, "east")
    p.dust("r2", *((x, 0) for x in range(turn + 2, r)), *((r, z) for z in range(4)))
    for i, d in enumerate(spread(STRETCH[2], r - 1)):
        p.repeater(r - 1 - i, 2, "west", d)
    p.repeater(r - 1, 3, "west")
    p.dust("r3", *((x, 3) for x in range(r - 1)), (0, 2), (0, 4))

    # Neighbouring turns on one side are one column apart, so that they do not touch.
    west = [0, 1, 1, 0, 0, 1]
    east = [r - 1, r - 1, r, r, r - 1, r - 1]
    runs = [range(west[i] + 1, east[i]) for i in range(ROWS)]
    # STOP is tapped after every second row, the last time with 7 rt more than the others. The
    # steps between the taps are made equal, and each has to be shorter than A.
    d, tail = [], 7
    for i in range(0, ROWS, 2):
        gap = (delay + tail) * (i + 2) // ROWS - (delay + tail) * i // ROWS
        if gap > RST_WIDTH - 2:
            raise ValueError("STOP would have a gap, the reset line needs more rows")
        d += spread(gap - tail * (i == ROWS - 2), len(runs[i]) + len(runs[i + 1]))
    for i, xs in enumerate(runs):
        z, eastward = 4 + i, i % 2 == 0
        for x in xs if eastward else reversed(xs):
            p.repeater(x, z, "east" if eastward else "west", d.pop(0))
        end = (east if eastward else west)[i]
        net = "rst" if i == ROWS - 1 else f"r{4 + i}"
        p.dust(net, (end, z), *([(end, z + 1)] if i < ROWS - 1 else []))
    p.dust("stop", *((-2, z) for z in range(3, 10)))
    p.repeater(-1, 3, "west")
    p.repeater(0, 5, "west")
    p.dust("stop", (-1, 5))
    p.repeater(-1, 7, "west")
    p.repeater(0, 9, "west", 4)
    p.repeater(-1, 9, "west", 4)
    return p


def port(net, face, out):
    """Repeater on the box edge at z = 0 (north) or, with the box depth as face, south."""
    p = Part()
    north = face == 0
    inward = "south" if north else "north"
    outward = "north" if north else "south"
    z = 0 if north else face - 1
    p.repeater(0, z, outward if out else inward)
    p.dust(net, (0, 1 if north else z - 1))
    return p
