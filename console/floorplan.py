"""Where the modules stand. Run: python -m console.floorplan [seconds] [seeds]

Searches positions, quarter turns and mirror images of the modules by simulated annealing and
writes the best plan that can be wired to floorplan.json. The cost is the length of the wires,
weighted by how much their delay costs, plus the floor area. The screen keeps its orientation
and stands at the south edge, nothing may be in front of it.
"""
import importlib
import json
import math
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

from rsc.blocks import load

from . import arch, panel
from .wiring import Router, RoutingError

HERE = Path(__file__).resolve().parent
PLAN = HERE / "floorplan.json"
LAYERS = 3
FLOOR = 2 * LAYERS            # y of the module floors
PORT_GAP, SIDE_GAP = 7, 2     # free blocks a module wants in front of a face with ports, without
VIEW = 10                     # blocks between the screen and the panel
EDGE = 6                      # room for wires around the modules
AREA = 0.05                   # price of a square block, in weighted blocks of wire
NORMAL, SHORT, LONG = 1.0, 1.5, 0.5
WEIGHT = {**{f"PC{i}": 3 for i in range(7)}, **{f"I{i}": 2 for i in range(16)},
          **{f"{b}{i}": NORMAL for b in "ABD" for i in range(8)},
          **{f"{b}{i}": LONG for b in "WM" for i in range(8)},
          **{s: NORMAL for s in arch.OPS}, "HALT": SHORT, "SHORT": SHORT, "LONG": SHORT,
          "P1": 1, "P2": 1, "P3": 1, "KP": SHORT, "HIT": LONG, "INH": 1, "Z": 0.5, "C": 0.5}
OTHER = 0.2


@lru_cache(None)
def part(name, turns=0, flip=False):
    """(grid at rest, {port: (cell, outward)}) of a module, moved to its corner (0, 0, 0)."""
    folder = HERE / "modules" / name
    grid = load(folder / f"{name}.schem")
    ports = json.loads((folder / "ports.json").read_text())
    if flip:
        grid = grid.mirrored()
        ports = {n: ((-x, y, z), d) for n, ((x, y, z), d) in ports.items()}
    grid = grid.rotated(turns)
    order = ["north", "east", "south", "west"]
    for _ in range(turns):
        ports = {n: ((-z, y, x), order[(order.index(d) + 1) % 4]) for n, ((x, y, z), d) in ports.items()}
    lo, hi = grid.bounds()
    moved = type(grid)()
    moved.paste(grid, tuple(-v for v in lo))
    ports = {n: (tuple(a - b for a, b in zip(c, lo)), d) for n, (c, d) in ports.items()}
    return moved, ports, tuple(b - a + 1 for a, b in zip(lo, hi))


def write_ports():
    """ports.json of every module, from its generator. The outward side follows from the cell."""
    for name in arch.MODULES:
        grid, ins, outs = importlib.import_module(f"console.modules.{name}.generate").build()
        flip = {"north": "south", "south": "north"}
        ports = {n: (c, flip[d]) for n, (c, d) in ins.items()} | dict(outs)
        (HERE / "modules" / name / "ports.json").write_text(json.dumps(ports, sort_keys=True) + "\n")


def odd_offset(ports):
    """Parity (x, z) the corner needs so that all ports are on the grid across their direction."""
    need = {}
    for (x, _, z), d in ports.values():
        axis, v = ("x", x) if d in ("north", "south") else ("z", z)
        assert need.setdefault(axis, v % 2) == v % 2
    return need.get("x", 0), need.get("z", 0)


class Layout:
    """place: {module: (x, z, turns, flip)}, the corner of its box."""

    def __init__(self, place):
        self.place = dict(place)

    def size(self, name):
        _, _, turns, flip = self.place[name]
        return part(name, turns, flip)[2]

    def pins(self, name):
        x, z, turns, flip = self.place[name]
        return {p: ((c[0] + x, c[1] + FLOOR, c[2] + z), d)
                for p, (c, d) in part(name, turns, flip)[1].items()}

    def box(self, name):
        """Ground the module claims, with half of the free space around it."""
        x, z, turns, flip = self.place[name]
        sx, _, sz = self.size(name)
        faces = {d for _, d in part(name, turns, flip)[1].values()}
        gap = {d: PORT_GAP if d in faces else SIDE_GAP for d in ("north", "south", "east", "west")}
        return x - gap["west"], z - gap["north"], x + sx + gap["east"], z + sz + gap["south"]

    def overlap(self):
        boxes, total = [self.box(n) for n in self.place], 0
        for i, a in enumerate(boxes):
            for b in boxes[:i]:
                w, d = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
                if w > 0 and d > 0:
                    total += min(w, d) * 8 + 40
        return total

    def panel(self):
        x, z, _, _ = self.place["screen"]
        sx, _, sz = self.size("screen")
        return (x + sx // 2) // 2 * 2, (z + sz + VIEW) // 2 * 2

    def all_pins(self):
        out = {(n, p): v for n in self.place for p, v in self.pins(n).items()}
        for p, cell in panel.build(*self.panel())[1].items():
            out["panel", p] = (cell, None)
        return out

    def cost(self):
        pins, total = self.all_pins(), 0
        for net, drivers, sinks in arch.nets():
            cells = [pins[p][0] for p in drivers + sinks if p in pins]
            if len(cells) < 2:
                continue
            xs, zs = [c[0] for c in cells], [c[2] for c in cells]
            total += WEIGHT.get(net, OTHER) * (max(xs) - min(xs) + max(zs) - min(zs))
        front = self.place["screen"][1] + self.size("screen")[2]
        boxes = [self.box(n) for n in self.place]
        behind = sum(max(0, self.place[n][1] + self.size(n)[2] - front) for n in self.place)
        w = max(b[2] for b in boxes) - min(b[0] for b in boxes)
        d = max(b[3] for b in boxes) - min(b[1] for b in boxes)
        return total + AREA * w * d + 60 * behind + 25 * self.overlap()


def snap(name, x, z, turns, flip):
    px, pz = odd_offset(part(name, turns, flip)[1])
    return x + (x + px) % 2, z + (z + pz) % 2, turns, flip


def anneal(seed, seconds):
    rnd, end = random.Random(seed), time.time() + seconds
    names = [n for n in arch.MODULES if (HERE / "modules" / n / "ports.json").exists()]
    now = Layout({n: snap(n, rnd.randrange(0, 120), rnd.randrange(0, 60), rnd.randrange(4) if n != "screen" else 0,
                          n != "screen" and rnd.random() < 0.5) for n in names})
    cost = now.cost()
    best, best_cost, start = dict(now.place), cost, time.time()
    while (t := time.time()) < end:
        heat = 400 * (1 - (t - start) / seconds) ** 3 + 0.5
        n = rnd.choice(names)
        old = dict(now.place)
        x, z, turns, flip = now.place[n]
        kind = rnd.random()
        if kind < 0.6:
            reach = 2 + int(heat / 8)
            now.place[n] = snap(n, x + rnd.randint(-reach, reach), z + rnd.randint(-reach, reach), turns, flip)
        elif kind < 0.8 and n != "screen":
            now.place[n] = snap(n, x, z, rnd.randrange(4), rnd.random() < 0.5)
        else:
            m = rnd.choice(names)
            a, b = now.place[n], now.place[m]
            now.place[n] = snap(n, b[0], b[1], a[2], a[3])
            now.place[m] = snap(m, a[0], a[1], b[2], b[3])
        new = now.cost()
        if new <= cost or rnd.random() < math.exp((cost - new) / heat):
            cost = new
            if cost < best_cost:
                best, best_cost = dict(now.place), cost
        else:
            now.place = old
    return best_cost, Layout(best).overlap(), best


def router(layout, rounds=300):
    """The routed wiring of a layout whose pins all exist."""
    pins = layout.all_pins()
    boxes = [layout.box(n) for n in layout.place]
    px, pz = layout.panel()
    x0, z0 = (min(b[i] for b in boxes) // 2 * 2 - EDGE for i in (0, 1))
    x1 = max(b[2] for b in boxes) // 2 * 2 + EDGE
    front = layout.place["screen"][1] + layout.size("screen")[2]
    z1 = pz - 2
    # In front of the screen only the lowest layer is allowed, so that nothing hides the picture.
    walls = [(2 * k + 1, x, z) for k in range(1, LAYERS) for x in range(x0, x1 + 1, 2)
             for z in range(front // 2 * 2 + 2, z1 + 1, 2)]
    nets = {n: ([pins[p] for p in d], [pins[p] for p in s]) for n, d, s in arch.nets()
            if all(p in pins for p in d + s)}
    weight = {n: 0.6 * min(1, WEIGHT.get(n, 0)) for n in nets}
    return Router(nets, (x0, z0, x1, z1), weight, LAYERS, walls).run(rounds)


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 50
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    with ProcessPoolExecutor(4) as pool:
        found = sorted(pool.map(anneal, range(seeds), [seconds] * seeds), key=lambda f: f[0])
    for cost, overlap, place in found:
        print(f"cost {cost:.0f}, overlap {overlap}", place)
        if overlap:
            continue
        try:
            router(Layout(place))
        except RoutingError as e:
            print(e)
            continue
        PLAN.write_text(json.dumps(place, indent=1) + "\n")
        return print("written")
    sys.exit("no plan could be wired")


if __name__ == "__main__":
    main()
