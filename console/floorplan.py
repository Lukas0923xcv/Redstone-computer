"""Where the modules stand. Run: python -m console.floorplan [seconds] [seeds]

Searches positions, quarter turns and mirror images of the modules by simulated annealing
(sim/src/bin/place.rs) and writes the best plan that can be wired to floorplan.json. The cost is
the length of the longest signal paths, which set the clock (see timing.py), the length of all
wires and the floor area. The screen keeps its orientation and stands at the south edge, nothing
may be in front of it.
"""
import importlib
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

from rsc.blocks import load

from . import arch, panel
from .timing import measured
from .wiring import BINARY as ROUTE
from .wiring import Router, RoutingError

HERE = Path(__file__).resolve().parent
PLAN = HERE / "floorplan.json"
LAYERS = 4
FLOOR = 2 * LAYERS            # y of the module floors
PORT_GAP, FULL_GAP = 4, 3     # free blocks in front of a face with ports, and more if it is full
SIDE_GAP = 2                  # in front of a face without ports
VIEW = 10                     # blocks between the screen and the panel
EDGE = 6                      # room for wires around the modules
REACH = 12                    # blocks of wire per rt, for the search only
AREA, LENGTH, OVERLAP = 0.06, 0.25, 25
PATH = 4                      # price of a block on the longest path of a phase
WEIGHT = {**{f"PC{i}": 3 for i in range(7)}, **{f"I{i}": 2 for i in range(16)},
          **{f"{b}{i}": 1 for b in "ABDWM" for i in range(8)},
          **{s: 1.5 for s in (*arch.OPS, "HALT", "SHORT", "LONG", "HIT", "INH", "P3")}, "P1": 0.2, "P2": 0.2}
OTHER = 0.5                   # both only for the router: 0 = least wire, 1 and more = shortest ways
# Block changes per block of wire, measured in Pong, against 1.2 of the data lines.
BUSY = {"P1": 4, "P2": 4, "P3": 4, **{n: 1.5 for n in ("RWE", "SHORT", "LONG", "HALT", "SET", "CLR", "PIX", "INH")}}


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
        flip = {"north": "south", "south": "north", "east": "west", "west": "east"}
        ports = {n: (c, flip[d]) for n, (c, d) in ins.items()} | dict(outs)
        (HERE / "modules" / name / "ports.json").write_text(json.dumps(ports, sort_keys=True) + "\n")


def paths():
    """(groups {name: connections}, phases [[(rt, {group: sign})]]): the paths that set the clock,
    a short form of timing.constraints. P1 or P2 arriving late at the end of a path helps."""
    b = arch.bus
    bits = range(8)
    groups = {"P3": [("clock", "P3", "pc", "P3")],
              "PC": [("pc", f"PC{i}", "rom", f"A{i}") for i in range(7)],
              "Ictl": [("rom", i, "control", i) for i in arch.MODULES["control"].ins if i[0] == "I"],
              "Ipc": [("rom", i, "pc", i) for i in b("I", range(16)) if i in arch.MODULES["pc"].ins],
              "Ireg": [("rom", f"I{k + i}", "regfile", f"{r}{i}") for r, k in (("RB", 3), ("RA", 6))
                       for i in range(3)],
              "AB": [("regfile", f"{x}{i}", "alu", f"{x}{i}") for x in "AB" for i in bits],
              "Dalu": [("alu", f"D{i}", "regfile", f"D{i}") for i in bits],
              "Dctl": [("control", f"D{i}", "regfile", f"D{i}") for i in bits],
              "ops": [("control", o, "alu", o) for o in (*arch.OPS, "CE")],
              "gate": [("control", s, "clock", s) for s in ("HALT", "SHORT", "LONG")],
              "pix": [("control", s, "screen", s) for s in ("PIX", "SET", "CLR", "MRE")],
              "W": [("regfile", f"W{i}", "screen", f"W{i}") for i in bits],
              "M": [("screen", f"M{i}", "regfile", f"M{i}") for i in bits] + [("screen", "INH", "regfile", "INH")],
              "HIT": [("screen", "HIT", "alu", "HIT")]}
    for p in ("P1", "P2"):
        groups |= {p + m: [("clock", p, m, p)] for m in arch.MODULES if p in arch.MODULES[m].ins}
    D = measured
    start = {"P3": 1, "PC": 1}
    instr = D("pc", "P3", "PC") + D("rom", "A", "I")
    dec = instr + D("control", "I", "every output"), start | {"Ictl": 1}
    regs = instr + D("regfile", "RA, RB", "A, B"), start | {"Ireg": 1}
    d = D("regfile", "D", "W latch")
    alu, alu_flags = D("alu", "A, B, operation", "D") + d, D("alu", "A, B, operation", "flag capture latch")

    def path(begin, rt, *groups, late=None):
        return begin[0] + rt, begin[1] | dict.fromkeys(groups, 1) | ({late: -1} if late else {})

    short = [path(dec, D("clock", "HALT, SHORT, LONG", "phase gate"), "gate"),
             path(dec, d, "Dctl", late="P1regfile"),
             path(dec, D("alu", "operation", "D off") + d, "ops", "Dalu", late="P1regfile"),
             path((instr, start), D("pc", "I, Z, C, KP, KI", "next-PC latch"), "Ipc", late="P1pc"),
             path(dec, D("screen", "controls", "M, HIT, INH off") + D("regfile", "M, MRE, W", "registers") - 16,
                  "pix", "M", late="P2regfile")]
    normal = short + [path(regs, alu, "AB", "Dalu", late="P1regfile"),
                      path(dec, alu, "ops", "Dalu", late="P1regfile"),
                      path(regs, alu_flags, "AB", late="P1alu")]
    at_screen = D("regfile", "P1", "W"), {"P1regfile": 1, "W": 1}
    long = [path(at_screen, D("screen", "W, MRE", "M") + D("regfile", "M, MRE, W", "registers"),
                 "M", late="P2regfile"),
            path(at_screen, D("screen", "W, PIX, SET, CLR", "HIT, INH") + D("alu", "HIT, FE", "flag latch"),
                 "HIT", late="P2alu"),
            path(at_screen, D("screen", "W, B, MWE", "pixel latches"), late="P2screen")]
    return groups, [short, normal, long]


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
        faces = [d for _, d in part(name, turns, flip)[1].values()]
        gap = {d: PORT_GAP + round(FULL_GAP * 2 * faces.count(d) / width) if d in faces else SIDE_GAP
               for d, width in (("north", sx), ("south", sx), ("east", sz), ("west", sz))}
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


def search(seconds, seed=0, threads=4):
    """[(cost, overlap, place)], best first."""
    names = ["screen", *(n for n in arch.MODULES if n != "screen")]
    order = {n: list(part(n)[1]) for n in names}
    order["screen"] += list(PANEL := panel.build(0, 0)[1])
    text = [f"{seconds} {threads} {seed} {AREA} {OVERLAP} {len(names)}"]
    for n in names:
        text.append(f"{int(n != 'screen')} {len(order[n])}")
        for side in range(8):
            one = Layout({n: snap(n, 0, 0, side % 4, side > 3)})
            x, z = one.place[n][:2]
            pins = {p: c for p, (c, _) in one.pins(n).items()}
            if n == "screen":
                px, pz = one.panel()
                pins |= {p: (cx + px, cy, cz + pz) for p, (cx, cy, cz) in PANEL.items()}
            size, box = one.size(n), one.box(n)
            text.append(" ".join(map(str, [
                size[0], size[2], x % 2, z % 2, x - box[0], z - box[1], box[2] - x - size[0], box[3] - z - size[2],
                *(v for p in order[n] for v in (pins[p][0] - x, pins[p][2] - z))])))

    def pin(module, port):
        m = "screen" if module == "panel" else module
        return f"{names.index(m)} {order[m].index(port)}"

    nets = arch.nets()
    text.append(str(len(nets)))
    text += [f"{LENGTH * BUSY.get(n, 1)} {len(d + s)} " + " ".join(pin(*p) for p in d + s) for n, d, s in nets]
    groups, phases = paths()
    text.append(str(len(groups)))
    text += [f"{len(g)} " + " ".join(f"{pin(a, p)} {pin(b, q)}" for a, p, b, q in g) for g in groups.values()]
    text.append(str(len(phases)))
    for phase in phases:
        text.append(f"{PATH} {len(phase)}")
        text += [f"{rt * REACH} {len(on)} " + " ".join(f"{f} {list(groups).index(g)}" for g, f in on.items())
                 for rt, on in phase]
    out = subprocess.run([str(ROUTE.with_name("place"))], input="\n".join(text), capture_output=True,
                         text=True, check=True).stdout
    found = []
    for line in out.splitlines():
        cost, overlap, *v = line.split()
        v = list(map(int, v))
        dx, dz = min(v[::3]) // 2 * 2, min(v[1::3]) // 2 * 2
        found.append((float(cost), int(overlap), {
            n: (v[3 * i] - dx, v[3 * i + 1] - dz, v[3 * i + 2] % 4, v[3 * i + 2] > 3) for i, n in enumerate(names)}))
    return found


def snap(name, x, z, turns, flip):
    px, pz = odd_offset(part(name, turns, flip)[1])
    return x + (x + px) % 2, z + (z + pz) % 2, turns, flip


def router(layout, rounds=120):
    """The routed wiring of a layout whose pins all exist."""
    pins = layout.all_pins()
    boxes = [layout.box(n) for n in layout.place]
    px, pz = layout.panel()
    x0, z0 = (min(b[i] for b in boxes) // 2 * 2 - EDGE for i in (0, 1))
    x1 = max(b[2] for b in boxes) // 2 * 2 + EDGE
    front = layout.place["screen"][1] + layout.size("screen")[2]
    z1 = pz - 2
    # In front of the screen only the lowest layer is allowed, so that nothing hides the picture.
    left, right = layout.place["screen"][0], layout.place["screen"][0] + layout.size("screen")[0]
    walls = [(2 * k + 1, x, z) for k in range(1, LAYERS) for x in range(x0, x1 + 1, 2) if left - 4 <= x < right + 4
             for z in range(front // 2 * 2 + 2, z1 + 1, 2)]
    nets = {n: ([pins[p] for p in d], [pins[p] for p in s]) for n, d, s in arch.nets()
            if all(p in pins for p in d + s)}
    weight = {n: 0.6 * min(1, WEIGHT.get(n, OTHER)) for n in nets}
    return Router(nets, (x0, z0, x1, z1), weight, LAYERS, walls).run(rounds)


def widen(place, nodes, by=4):
    """The plan with more room where the wires were stuck: everything on one side moves away."""
    middle = [sorted(n[i] for n in nodes)[len(nodes) // 2] for i in (1, 2)]
    boxes = {n: (*p[:2], p[0] + Layout(place).size(n)[0], p[1] + Layout(place).size(n)[2])
             for n, p in place.items()}
    gaps = {}
    for axis in (0, 1):
        c, d = middle[axis], middle[1 - axis]
        faced = [b for b in boxes.values() if b[1 - axis] - 4 <= d <= b[3 - axis] + 4]
        gaps[axis] = min((b[axis] - c for b in faced if b[axis] >= c - 4), default=99) \
            + min((c - b[2 + axis] for b in faced if b[2 + axis] <= c + 4), default=99)
    axis = min(gaps, key=gaps.get)
    out = dict(place)
    for n, b in boxes.items():
        if (b[axis] + b[2 + axis]) / 2 > middle[axis] and b[axis] >= middle[axis] - 4:
            p = list(place[n])
            p[axis] += by
            out[n] = tuple(p)
    front = out["screen"][1] + Layout(out).size("screen")[2]
    late = max(p[1] + Layout(out).size(n)[2] for n, p in out.items()) - front
    if late > 0:
        x, z, *side = out["screen"]
        out["screen"] = x, z + late + late % 2, *side
    return out


def wired(place, tries=6):
    """(plan, {phase: rt}, repeaters), the plan widened where needed, or why it cannot be wired."""
    from .timing import Wires, constraints, spacing
    for left in reversed(range(tries)):
        try:
            r = router(Layout(place))
        except RoutingError as e:
            if not left or Layout(new := widen(place, e.nodes)).overlap() or new == place:
                return str(e)
            place = new
            continue
        gaps = {k: spacing(v) for k, v in constraints(Wires(r)).items()}
        return place, gaps, sum(len(r.repeaters(n)) for n in r.nets)


def main():
    from .timing import cycles
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 3
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    found = {json.dumps(p): c for s in range(seeds) for c, overlap, p in search(seconds, s) if not overlap}
    places = [json.loads(p) for p in sorted(found, key=found.get)[:8]]
    best = None
    with ProcessPoolExecutor(4) as pool:
        for place, result in zip(places, pool.map(wired, places)):
            print(f"cost {found[json.dumps(place)]:.0f}", end=", ", flush=True)
            if isinstance(result, str):
                print(result)
                continue
            place, gaps, repeaters = result
            boxes = [Layout(place).box(n) for n in place]
            size = [max(b[i + 2] for b in boxes) - min(b[i] for b in boxes) for i in (0, 1)]
            total = cycles(gaps)
            print("ground", size, total, gaps, f"{repeaters} repeaters", flush=True)
            if best is None or sum(total.values()) < best:
                best = sum(total.values())
                PLAN.write_text(json.dumps(place, indent=1) + "\n")
    sys.exit(None if best else "no plan could be wired")


if __name__ == "__main__":
    main()
