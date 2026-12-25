"""Control logic of the screen: address switch, data and read gates, hit, and MOVE's second write.

Three parts have a fixed place, north of the array: the address switch (slabs of NOR gates
between the W and A ports and the address lines), the gates of M at their ports, and the staircase
that collects HIT. The other gates are listed in GATES. place.py finds their positions and the
wires between them and stores both in layout.json.

A NOR gate is a block with a torch. Dust that points into the block or lies on it is an input.
The block keeps the inputs apart, so one signal can go to many gates without diodes.

Names: a trailing n means the signal is 0 when active.
"""
import json
from pathlib import Path

from rsc.blocks import DIRS, Grid, add, run_wire

LAYOUT = Path(__file__).with_name("layout.json")
BACK = 24                   # z of the array's plane 0
SLOTS = (0, 3, 6, 1, 4, 7, 2, 5)    # address bit of each pair of switch columns, from the west
SWITCH_X = 6
LOCK_Z, SELECT_Z, RISER_Z = 4, 11, 13
M_X = 38
HIT_X = 54
H_LANDING = (19, 20)        # x where the data lines run level on their way down, for repeaters
H_Y = 18                    # level at which the data lines begin their way down
READ_Z = BACK - 2
M_TAPS = (38, 40, 42, 44, 48, 50, 52, 46)   # x where each read line is tapped for M
TURN = ["east", "south", "west", "north"]


def slot_x(bit):
    return SWITCH_X + 4 * SLOTS.index(bit)


PORTS = {f"W{j}": (slot_x(j), 0) for j in range(8)}
PORTS |= {f"A{j}": (slot_x(j) + 2, 0) for j in range(8)}
PORTS |= {f"M{k}": (M_X + 2 * k, 0) for k in range(8)}
PORTS |= {"SET": (0, 4), "CLR": (0, 6), "B2": (0, 8), "B3": (0, 10), "B4": (0, 12),
          "P1": (0, 14), "P2": (0, 16), "RST": (0, 18), "B7": (0, 20),
          "B0": (2, 0), "B1": (4, 0),
          "MRE": (55, 16), "PIX": (55, 8), "HIT": (55, 10), "INH": (55, 12), "MWE": (55, 14),
          "B5": (55, 2), "B6": (55, 18)}
OUTPUTS = [f"M{k}" for k in range(8)] + ["HIT", "INH"]

# name: (kind, inputs of the block, inputs that join the output through a repeater)
GATES = {
    "SPn": ("nor", ["PIX"], ["KILL"]),            # 0: address from W as a pixel number
    "SBn": ("nor", ["MRE", "MWE"], ["KILL"]),     # 0: address from W as a byte number
    "SOn": ("nor", ["OLD"], []),                  # 0: address from the latched A
    "IDLEn": ("or", [], ["PIX", "MRE", "MWE", "KILL"]),   # 0: no row and no column
    "KILL": ("or", [], ["OLD", "RST", "RSTd"]),   # write 0, ignore the instruction
    "RSTd": ("delay", ["RST"], [4, 4, 4]),
    "SETn": ("nor", ["SET"], []),
    "CLRn": ("nor", ["CLR"], []),
    "MOVEn": ("or", [], ["SETn", "CLRn"]),
    "PIXn": ("nor", ["PIX"], []),
    "MREn": ("nor", ["MRE"], []),
    "P1n": ("nor", ["P1"], []),
    "P2n": ("nor", ["P2"], []),
    "SETg": ("nor", ["SETn", "KILL"], []),
    "MWEgn": ("nor", ["MWE"], ["KILL"]),
    "WEn": ("nor", ["MWE", "SET", "CLR"], []),
    "STR": ("nor", ["P2n", "WEn"], ["STR2", "RST"]),
    "CAP": ("nor", ["P1n", "MOVEn"], []),
    "LOCKA": ("nor", ["CAP"], []),
    "GO": ("nor", ["P2n", "HITq", "MOVEn"], []),   # a free MOVE commits
    "INH": ("minus", ["HITq", "MOVEn"], []),
    "HOLD": ("chain", ["P2"], [4, (0, 3), None]),
    "OLD": ("chain", ["GO"], [12, (4, 11), 7]),   # second output STR2
    "DATA": ("data", [f"B{k}" for k in range(8)] + ["MWEgn", "SETg"], []),
}


class Part:
    """A gate in its own coordinates, travelling east from (0, 0, 0)."""

    def __init__(self, name):
        self.name = name
        self.kind, self.ins, self.extra = GATES[name]
        self.cells = []      # (method, position, further arguments)
        self.goals = []      # (net, position, least level)
        self.starts = {}     # net: (position, level)
        getattr(self, "make_" + self.kind)()

    def put(self, what, pos, *args):
        self.cells.append((what, pos, args))

    def stub(self, net, cell, step):
        """Dust pointing into `cell`, and the dust next to it where the wire ends."""
        a = tuple(c + s for c, s in zip(cell, step))
        b = tuple(c + s for c, s in zip(a, step))
        self.put("dust", a)
        self.put("dust", b)
        self.goals.append((net, b, 2))

    def diode(self, net, cell, step, delay=1):
        a = tuple(c + s for c, s in zip(cell, step))
        b = tuple(c + s for c, s in zip(a, step))
        travel = next(d for d, v in DIRS.items() if v == tuple(-s for s in step))
        self.put("repeater", a, travel, delay)
        self.put("dust", b)
        self.goals.append((net, b, 1))

    def make_nor(self):
        self.put("solid", (0, 0, 0))
        self.put("wall_torch", (1, 0, 0), "east")
        self.put("dust", (2, 0, 0))
        steps = [(-1, 0, 0), (0, 0, 1), (0, 0, -1)]
        nets = list(self.ins)
        for net, step in zip(nets, steps):
            self.stub(net, (0, 0, 0), step)
        for net, step in zip(self.extra, steps[1:]):
            self.diode(net, (2, 0, 0), step)
        self.starts[self.name] = ((2, 0, 0), 15)

    def make_or(self):
        long = len(self.extra) > 3
        self.put("dust", (0, 0, 0))
        for net, step in zip(self.extra, [(-1, 0, 0), (0, 0, 1), (0, 0, -1)]):
            self.diode(net, (0, 0, 0), step)
        if long:
            self.put("dust", (1, 0, 0))
            self.put("dust", (2, 0, 0))
            self.diode(self.extra[3], (2, 0, 0), (0, 0, -1))
        self.starts[self.name] = ((2 * long, 0, 0), 13 if long else 15)

    def make_delay(self):
        self.put("dust", (0, 0, 0))
        self.goals.append((self.ins[0], (0, 0, 0), 1))
        for i, d in enumerate(self.extra):
            self.put("repeater", (i + 1, 0, 0), "east", d)
        self.put("dust", (len(self.extra) + 1, 0, 0))
        self.starts[self.name] = ((len(self.extra) + 1, 0, 0), 15)

    def make_minus(self):
        """The first input, unless the second is 1."""
        self.put("dust", (-1, 0, 0))
        self.goals.append((self.ins[0], (-1, 0, 0), 1))
        self.put("comparator", (0, 0, 0), "east")
        self.put("repeater", (0, 0, 1), "north")
        self.put("dust", (0, 0, 2))
        self.goals.append((self.ins[1], (0, 0, 2), 1))
        self.put("dust", (1, 0, 0))
        self.starts[self.name + "q"] = ((1, 0, 0), 1)

    def make_chain(self):
        """A pulse passes along a row of repeaters of 4 rt. Taps first..last join to one long
        pulse on a second line; one more tap leaves on the other side."""
        n, (first, last), single = self.extra
        self.put("dust", (0, 0, 0))
        self.goals.append((self.ins[0], (0, 0, 0), 2))
        for i in range(1, n):
            self.put("repeater", (2 * i - 1, 0, 0), "east", 4)
            self.put("dust", (2 * i, 0, 0))
        for i in range(first, last + 1):
            self.put("repeater", (2 * i, 0, -1), "north")
        for x in range(2 * first, 2 * last + 1):
            self.put("dust", (x, 0, -2))
        self.starts[self.name] = ((2 * last, 0, -2), 15 - 2 * (last - first))
        if single is not None:
            self.put("repeater", (2 * single, 0, 1), "south")
            self.put("dust", (2 * single, 0, 2))
            self.starts["STR2"] = ((2 * single, 0, 2), 15)

    def make_data(self):
        """Hk = NOT(SETg or Bk and not MWEgn), eight columns side by side."""
        for k in range(8):
            z = 2 * k
            self.goals.append((f"B{k}", (0, 0, z), 2))
            self.put("dust", (0, 0, z))
            self.put("dust", (1, 0, z))
            for x in (2, 5, 8):
                self.put("solid", (x, 0, z))
                self.put("wall_torch", (x + 1, 0, z), "east")
            for x in (4, 7, 10):
                self.put("dust", (x, 0, z))
            for x in (4, 7):    # the dust below would climb onto the line without this
                self.put("solid", (x, 1, z))
            self.starts[f"H{k}"] = ((10, 0, z), 15)
        for x, net in ((5, "MWEgn"), (8, "SETg")):
            for z in range(15):
                self.put("dust", (x, 1, z))
            self.put("repeater", (x, 1, 15), "north")
            self.put("dust", (x, 1, 16))
            self.goals.append((net, (x, 1, 16), 1))

    def placed(self, pos, turns):
        """The part at pos after `turns` clockwise quarter turns: (cells, goals, starts)."""
        def move(p):
            x, y, z = p
            for _ in range(turns):
                x, z = -z, x
            return (x + pos[0], y + pos[1], z + pos[2])

        def direction(a):
            return TURN[(TURN.index(a) + turns) % 4] if a in TURN else a
        return ([(w, move(p), tuple(direction(a) for a in args)) for w, p, args in self.cells],
                [(n, move(p), m) for n, p, m in self.goals],
                {n: (move(p), lvl) for n, (p, lvl) in self.starts.items()})


class Nets:
    def __init__(self):
        self.starts, self.goals = {}, {}

    def start(self, net, cell, level=15):
        assert net not in self.starts, net
        self.starts[net] = [(cell, level)]

    def goal(self, net, cell, least=1):
        self.goals.setdefault(net, []).append((cell, least))


def fixed(g, address, data, strobe, rows):
    """Everything with a fixed place. address, data, strobe: (z, y) of the lines under the
    array, rows: {(bit, v): cell} of the row decoder. Returns the open ends."""
    nets = Nets()
    ports = {}
    for name, (x, z) in PORTS.items():
        inward = {0: "south"}.get(z) if 0 < x < 55 else {0: "east", 55: "west"}[x]
        travel = inward if name not in OUTPUTS else {"south": "north", "west": "east"}[inward]
        g.repeater((x, 1, z), travel)
        ports[name] = ((x, 1, z), travel)
        inside = add((x, 1, z), inward)
        if name[0] not in "WAM" or not name[1:].isdigit():
            if (x, z) == (55, 18):      # right beside the staircase of HIT, which dust would touch
                g.repeater(inside, travel)
                inside = add(inside, travel)
            g.dust(inside)
            if x == 0 and z > BACK - 7:     # below the lines to the array
                for x in range(2, 8):
                    inside = (x, 1, z)
                    g.dust(inside)
            if name in OUTPUTS:
                nets.goal(name + "q", inside)
            else:
                nets.start(name, inside, 16 - inside[0] if x < 10 and z else 15)
    switch(g, nets)
    m_gates(g, nets)
    hit_riser(g, nets)
    lines(g, nets, address, data, strobe)
    for (bit, v), cell in rows.items():
        nets.goal(f"{bit}={v}", cell)
    return ports, nets


def switch(g, nets):
    """One staircase per address line collects up to four gates, one above the other:
    level 1 W as a pixel number, 3 W as a byte number, 5 the latched A, 7 no address at all."""
    west, east = SWITCH_X, SWITCH_X + 31
    for y, z, name in ((2, SELECT_Z, "SPn"), (4, SELECT_Z, "SBn"), (6, SELECT_Z, "SOn"),
                       (7, LOCK_Z, "LOCKA")):
        row = [(x, y, z) for x in range(west, east + 2 - east % 2)]
        row.reverse()       # from the east, so that the lines with the longest way start first
        run_wire(g, row, "west", 13, keep_dust=[c for c in row if c[0] % 2 == 0])
        nets.goal(name, row[0], 13)
    row = [(x, 8, SELECT_Z) for x in range(slot_x(7) + 2, slot_x(3) - 1, -1)]
    run_wire(g, row, "west", 13, keep_dust=[c for c in row if c[0] % 2 == 0])
    nets.goal("IDLEn", row[0], 13)
    for s, bit in enumerate(SLOTS):
        x = SWITCH_X + 4 * s
        for z in range(1, 11):
            g.dust((x, 1, z))
        gate_pair(g, x, 1)
        # A climbs to its latch at z = 6. The line that locks passes two levels above the input.
        for y, z in ((1, 1), (2, 2), (3, 3), (4, 2), (5, 3)):
            g.dust((x + 2, y, z), "glass")
        g.repeater((x + 1, 5, 3), "west", 4)
        for z in (3, 4, 5):
            g.dust((x, 5, z))
        g.repeater((x, 5, LOCK_Z + 2), "south", 2)
        g.repeater((x + 1, 5, LOCK_Z + 2), "west")
        g.dust((x + 2, 6, LOCK_Z + 1))
        g.dust((x + 2, 5, LOCK_Z + 2))
        for z in (7, 8, 9, 10):
            g.dust((x, 5, z))
        gate_pair(g, x, 5)
        if bit + 3 < 8:     # this bit of W is bit + 3 of a pixel number: over to the next pair
            # The next pair climbs at z = 6 too, so this one must arrive behind that place.
            for p in ((x + 1, 2, 6), (x + 2, 3, 6), (x + 3, 3, 6), (x + 3, 3, 7)):
                g.dust(p, "glass")
        if bit >= 3:
            for z in range(7, 11):
                g.dust((x, 3, z), "glass" if z < 10 else "stone")
            gate_pair(g, x, 3)
        top = 7 if bit in (3, 7) else 5
        for v in (0, 1):
            if top == 7:
                g.wall_torch((x + 2 * v, 7, SELECT_Z + 1), "south")
            for y in range(1, top + 1):
                g.dust((x + 2 * v, y, RISER_Z + 1 - y % 2), "glass")
            if bit >= 4:
                column = x + 2 * v
                level = lay(g, [(column, y, RISER_Z + 1 - y % 2) for y in range(1, 12)]
                    + [(column, 11, RISER_Z - 1), (column, 11, RISER_Z - 2)], 15)
                nets.start(f"Y{bit - 4}={v}", (column, 11, RISER_Z - 2), level)


def gate_pair(g, x, y):
    """From the signal at (x, y, 8..10): its own gate at x, that of its complement at x + 2."""
    g.dust((x + 1, y, 8))
    g.solid((x + 2, y, 8))
    g.wall_torch((x + 2, y, 9), "south")
    g.dust((x + 2, y, 10))
    for d in (0, 2):
        g.solid((x + d, y + 1, 10))
        g.wall_torch((x + d, y, SELECT_Z + 1), "south")


def m_gates(g, nets):
    from .columns import READ_LEVEL
    row = [(x, 2, 3) for x in range(53, M_X - 1, -1)]
    run_wire(g, row, "west", 13, keep_dust=[c for c in row if c[0] % 2 == 0])
    nets.goal("MREn", row[0], 13)
    for k in range(8):
        x, y = M_X + 2 * k, READ_LEVEL[k]
        g.dust((x, 1, 1))
        g.wall_torch((x, 1, 2), "north")
        g.solid((x, 1, 3))
        g.dust((x, 1, 4))
        g.solid((x, 2, 4))
        g.dust((x, 1, 5))
        nets.goal(f"G{k}n", (x, 1, 5), 2)
        x = M_TAPS[k]
        g.dust((x, y, READ_Z - 1))
        g.solid((x, y, READ_Z - 2))
        g.wall_torch((x, y, READ_Z - 3), "north")
        g.dust((x, y, READ_Z - 4))
        nets.start(f"G{k}n", (x, y, READ_Z - 4))


def hit_riser(g, nets):
    """HIT: any read line, unless PIX = 0, held while HOLD = 1."""
    z = READ_Z - 2
    for y in range(1, 16):
        g.dust((HIT_X, y, z - 1 + y % 2), "glass")
        if y % 2:
            g.repeater((HIT_X, y, z + 1), "north")
    g.comparator((HIT_X - 1, 15, z), "west")
    # Two repeaters each for PIXn and HOLD, to leave the output some room.
    for v in (z - 1, z - 2):
        g.repeater((HIT_X - 1, 15, v), "south")
    g.dust((HIT_X - 1, 15, z - 3))
    nets.goal("PIXn", (HIT_X - 1, 15, z - 3))
    x = HIT_X - 2
    g.dust((x, 15, z))
    g.repeater((x, 15, z - 1), "north")
    for v in (x - 1, x - 2):
        g.repeater((v, 15, z - 1), "east")
    g.dust((x - 3, 15, z - 1))
    nets.goal("HOLD", (x - 3, 15, z - 1))
    g.dust((x, 15, z - 2))
    nets.start("HITq", (x, 15, z - 2))


def lay(g, path, level):
    """Dust along the path, with repeaters where the level would run out. The level counts for the
    first cell. Steps down stand on stone. Returns the level at the end."""
    step = lambda a, b: tuple(q - p for p, q in zip(a, b))
    names = {v: k for k, v in DIRS.items()}

    def flat(i):
        """A repeater can stand at i: dust before and after it, all in one line."""
        if not 0 < i < len(path) - 1:
            return False
        d = step(path[i - 1], path[i])
        return d == step(path[i], path[i + 1]) and d in names

    i = 0
    while i < len(path):
        if i and path[i - 1] in g.cells and g.cells[path[i - 1]][0] == "repeater":
            level = 15
        later = next((j for j in range(i + 1, len(path)) if flat(j)), None)
        # The dust before the next place for a repeater still needs a level.
        if flat(i) and (later is not None and level - (later - 1 - i) < 1
                        or later is None and level - (len(path) - 1 - i) < 1):
            g.repeater(path[i], names[step(path[i - 1], path[i])], block="glass")
        else:
            down = i + 1 < len(path) and path[i + 1][1] < path[i][1]
            if path[i] not in g.cells:
                g.dust(path[i], "stone" if down else "glass")
            assert level > 0, ("no level left", path[i])
        level -= 1
        i += 1
    return level + 1


def lower(x, y, z, end, first, steps):
    """South from z to end, `steps` levels down in all, one at every second block from `first`.
    In a stack two levels apart the stone below one wire cuts the steps of the wire under it, so
    the steps must not follow each other directly."""
    out = []
    for v in range(z, end + 1):
        done = min(steps, max(0, (v - first + 1) // 2))
        out.append((x, y - done, v))
    return out


def lines(g, nets, address, data, strobe):
    """The stacks of lines from the switch and the data gates around the corner to the array.

    Seen from the corner, the stack that goes furthest south lies outside: z = BACK - 8 and x = 1
    for plane 13, BACK - 6 and x = 3 for plane 8, BACK - 4 and x = 5 for the data in plane 3."""
    for (bit, v), (plane, y) in address.items():
        x0, end = slot_x(int(bit[1])) + 2 * v, BACK + plane
        x1, z, first, raised = (1, BACK - 8, BACK + 1, 5) if plane == 13 else (3, BACK - 6, BACK - 4, 4)
        top = y + raised
        path = [(x0, h, RISER_Z + 1 - h % 2) for h in range(1, top + 1)]
        path += [(x0, top, v) for v in range(RISER_Z + 2, z)]
        path += [(x, top, z) for x in range(x0, x1, -1)]
        path += lower(x1, top, z, end, first, raised)
        path += [(x, y, end) for x in range(x1 + 1, 6)]
        lay(g, path, 15)
        g.repeater((6, y, end), "east")
    for k, (plane, y) in data.items():
        end = BACK + plane
        x1, z, first, raised, turn = (5, BACK - 4, BACK - 3, 2, 13 - k) if plane == 3 \
            else (3, BACK - 6, BACK - 4, 4, 15 - k)
        top = y + raised
        rise = [(turn, top, z)]
        while rise[-1][1] < H_Y:
            x, h, _ = rise[-1]
            rise.append((x + 1, h + (x + 1 not in H_LANDING), z))
        rise = rise[1:]
        path = rise[::-1] + [(x, top, z) for x in range(turn, x1, -1)]
        path += lower(x1, top, z, end, first, raised)
        path += [(x, y, end) for x in range(x1 + 1, 6)]
        lay(g, path, 12)
        nets.goal(f"H{k}", path[0], 12)
        g.repeater((6, y, end), "east")
    z, y = strobe[0] + BACK, strobe[1]
    path = [(3, y, v) for v in range(BACK + 2, z + 1)] + [(4, y, z), (5, y, z)]
    for c in path:
        g.dust(c, "glass")
    nets.goal("STR", path[0], len(path))
    g.repeater((6, y, z), "east")


def build_parts(g, nets, places):
    for name, (pos, turns) in places.items():
        cells, goals, starts = Part(name).placed(tuple(pos), turns)
        for what, p, args in cells:
            getattr(g, what)(p, *args)
        for net, p, least in goals:
            nets.goal(net, p, least)
        for net, (p, level) in starts.items():
            nets.start(net, p, level)


def build_wires(g, wires):
    for cells in wires.values():
        for x, y, z, stone in cells["dust"]:
            if (x, y, z) not in g.cells:
                g.dust((x, y, z), "stone" if stone else "glass")
        for x, y, z, d in cells["repeaters"]:
            g.repeater((x, y, z), ["east", "west", "south", "north"][d], block="glass")


def core():
    """Array, decoders and the lines under the array, at their final place."""
    from . import columns, rows
    from .array import Array
    inner = Grid()
    a = Array(inner, 7, 16)
    ends = columns.build(inner, a, 7, M_TAPS)
    decoder = {k: (x, y, z + BACK) for k, ((x, y, z), _) in rows.build(inner, a).items()}
    a.build()
    g = Grid()
    g.paste(inner, (0, 0, BACK))
    return g, a, ends, decoder


def assemble(places, wires):
    g, a, ends, decoder = core()
    ports, nets = fixed(g, ends["address"], ends["data"], ends["strobe"], decoder)
    build_parts(g, nets, places)
    if wires:
        build_wires(g, wires)
    return g, a, ports, nets


def layout():
    return json.loads(LAYOUT.read_text())
