"""Stacked planes of parallel dust lines, each plane the NAND of the one above.

Even planes run along z on odd x, odd planes along x on even z, two blocks lower per plane.
Where an upper line feeds a lower one, a torch hangs off the upper line's block directly
above the lower dust, so the lower line carries NAND of everything that feeds it. This is
the coupling of rsc/pla.py, repeated over any number of planes.
"""
from rsc.blocks import Grid


class Line:
    def __init__(self, name, plane, track):
        self.name, self.plane, self.track = name, plane, track
        self.fed_by = []    # (upper line, side of it the torch hangs on)
        self.feeds = []     # lower lines
        self.sources = {}   # position: level, for signals that do not come from a torch above
        self.taps = set()   # further positions that must be reached

    def all_sources(self):
        return {**{u.track + side: 15 for u, side in self.fed_by}, **self.sources}

    def all_taps(self):
        return self.taps | {low.track for low in self.feeds}

    def span(self):
        points = [*self.all_sources(), *self.all_taps()]
        return min(points), max(points)


class Cascade:
    def __init__(self, planes):
        self.planes, self.lines, self.inverters = planes, {}, []

    def line(self, name, plane, track=None):
        assert name not in self.lines, name
        self.lines[name] = Line(name, plane, track)
        return self.lines[name]

    def nand(self, name, plane, track, feeds):
        """New line fed by `feeds`: line names, or (name, side) to hang the torch on -1."""
        low = self.line(name, plane, track)
        for f in feeds:
            self.couple(f, name)
        return low

    def couple(self, upper, lower):
        upper, side = (upper, 1) if isinstance(upper, str) else upper
        up, low = self.lines[upper], self.lines[lower]
        assert low.plane == up.plane + 1
        up.feeds.append(low)
        low.fed_by.append((up, side))

    def invert(self, name, source, last, step):
        """Continue `source` inverted on the same track: dust at `last`, block, torch, dust."""
        up = self.lines[source]
        up.taps.add(last)
        low = self.line(name, up.plane, up.track)
        low.sources[last + 3 * step] = 15
        self.inverters.append((up, last, step))

    def pack(self, plane, slots, allowed=lambda line: lambda z: True):
        """Give every line of an x plane without a track a row, sharing rows where spans allow."""
        used = {}
        for line in self.lines.values():
            if line.plane == plane and line.track is not None:
                used.setdefault(line.track, []).append(line.span())
        todo = [line for line in self.lines.values() if line.plane == plane and line.track is None]

        def choices(line):
            lo, hi = line.span()
            ok = allowed(line)
            return [z for z in slots if ok(z)
                    and all(hi + 1 < a or b + 1 < lo for a, b in used.get(z, []))]

        while todo:  # the line with the fewest rows left goes first
            line = min(todo, key=lambda n: (len(choices(n)), n.span()[0] - n.span()[1], n.name))
            free = choices(line)
            if not free:
                raise ValueError(f"no row left for {line.name}")
            # Prefer the row whose neighbours in x are closest, to waste little of it.
            lo, hi = line.span()
            line.track = min(free, key=lambda z: (min(
                [min(abs(a - hi), abs(lo - b)) for a, b in used.get(z, [])], default=99), z))
            used.setdefault(line.track, []).append((lo, hi))
            todo.remove(line)

    # -- timing ------------------------------------------------------------------------
    def arrival(self, name, at, start):
        """Upper bound in rt for the last change at position `at` of a line: the longest
        path over all sources, whether or not some input can exercise it. start: delay of
        the lines that enter from outside."""
        memo = {}
        inverted = {(up.plane, up.track, last + 3 * step): (up, last)
                    for up, last, step in self.inverters}

        def torches(line):
            """Tick at which each source of the line can last change."""
            if line.name not in memo:
                memo[line.name] = {u.track + side: late(u, line.track) + 1 for u, side in line.fed_by}
                for p in line.sources:
                    before = inverted.get((line.plane, line.track, p))
                    memo[line.name][p] = late(*before) + 1 if before else start[line.name]
            return memo[line.name]

        def late(line, p):
            reps = place_repeaters(line.all_sources(), line.all_taps(), line.name)
            return max(t + sum(min(s, p) < r < max(s, p) for r in reps)
                       for s, t in torches(line).items())

        return late(self.lines[name], at)

    # -- blocks ------------------------------------------------------------------------
    def height(self, plane):
        return 1 + 2 * (self.planes - 1 - plane)

    def cell(self, line, p):
        y = self.height(line.plane)
        return (line.track, y, p) if line.plane % 2 == 0 else (p, y, line.track)

    def build(self, grid=None):
        g = grid or Grid()
        taken = {}

        def claim(plane, track, cells, owner):
            for p in cells:
                for q in (p - 1, p, p + 1):
                    other = taken.get((plane, track, q))
                    if other not in (None, owner):
                        raise ValueError(f"{owner} touches {other} at {q}, plane {plane}, track {track}")
            for p in cells:
                taken[plane, track, p] = owner

        for line in self.lines.values():
            lo, hi = line.span()
            claim(line.plane, line.track, range(lo, hi + 1), line.name)
            ew = ("north", "south") if line.plane % 2 == 0 else ("west", "east")
            reps = place_repeaters(line.all_sources(), line.all_taps(), line.name)
            for p in range(lo, hi + 1):
                if p in reps:
                    g.repeater(self.cell(line, p), ew[reps[p] > 0])
                else:
                    g.dust(self.cell(line, p))
            for up, side in line.fed_by:
                x, y, z = self.cell(line, up.track + side)
                away = {(0, 1): "east", (0, -1): "west", (1, 1): "south", (1, -1): "north"}
                g.wall_torch((x, y + 1, z), away[up.plane % 2, side])
        for up, last, step in self.inverters:
            assert up.plane % 2 == 0
            g.solid(self.cell(up, last + step))
            g.wall_torch(self.cell(up, last + 2 * step), "south" if step > 0 else "north")
        return g


def reach(start, level, step, reps, stop):
    """Levels a source at `start` gives the cells up to `stop`, going in direction step."""
    out, p = {start: level}, start
    while p != stop:
        p += step
        if p in reps:
            level = 16 if reps[p] == step and level >= 1 else 0
            out[p] = 15 if level else 0
        else:
            level = max(level - 1, 0)
            out[p] = level
    return out


def place_repeaters(sources, taps, name=""):
    """{position: direction} so that every source alone reaches every tap."""
    reps, fixed = {}, set(sources) | set(taps)
    needs = [(s, t) for s in sources for t in taps if s != t]
    needs.sort(key=lambda n: -abs(n[0] - n[1]))

    def free(p, step):
        return p not in fixed and p not in reps and all(
            (t > s) == (step > 0) for s, t in needs if min(s, t) < p < max(s, t))

    while True:
        for s, t in needs:
            step = 1 if t > s else -1
            levels = reach(s, sources[s], step, reps, t)
            if levels[t] < 1:
                break
        else:
            return reps
        dead = next(p for p in range(s, t + step, step) if levels[p] < 1)
        spot = next((p for p in range(dead, s, -step) if free(p, step)), None)
        if spot is None or any(p in reps for p in range(spot, dead, step)):
            raise ValueError(f"{name}: no room for a repeater between {s} and {t}")
        reps[spot] = step
