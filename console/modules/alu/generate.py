"""8-bit ALU with flags. Run: python -m console.modules.alu.generate

netlist.py says what is connected, the layout_*.txt files where the parts are. This file puts
eight equal bit slices between the two end sections, adds the repeaters that long lines need,
and writes alu.schem and the block count.
"""
from pathlib import Path

from console.check import ACTIVE
from console.modules.alu.layout import read, repeat, shift
from console.modules.alu.netlist import EAST, PITCH, ROWS, SLICE, WEST
from rsc.blocks import DIRS, Grid, add
from rsc.sim import Sim

HERE = Path(__file__).parent
BITS = 8
WEST_COLUMNS = 8      # x of bit 0
WEAK = 6              # level that is sure to come out of a comparator on a row
CHAIN = {f"Cc{i}" for i in range(BITS - 1)}
CARRY = 6             # least level a carry may have when it leaves a bit
KEEP = 2              # finished slices the end sections were searched against


def moved(c, dx):
    c.parts = {n: (p, s.moved(dx)) for n, (p, s) in c.parts.items()}
    c.dust = {n: {shift(q, dx) for q in cells} for n, cells in c.dust.items()}
    c.blocks = {shift(q, dx) for q in c.blocks}
    return c


def circuit():
    c = repeat(read(HERE / "layout_slice.txt", SLICE), BITS, PITCH, ROWS, WEST_COLUMNS)
    # Bit 0 shifts out into the row that takes it to the carry flag.
    c.parts["SH0"] = c.parts["SH0"][0]._replace(outputs=("SH0",)), c.parts["SH0"][1]
    c.dust.pop("o.-1", None)
    c.trim(keep=["SH0"])   # the end sections were searched against trimmed slices too
    c.join(read(HERE / "layout_west.txt", WEST))
    del c.parts["Tar7"]     # CE and SUB already hold back the last carry
    c.join(moved(read(HERE / "layout_east.txt", EAST), WEST_COLUMNS + (BITS - KEEP) * PITCH))
    c.trim()
    refresh(c, "SH0", "SH0", WEAK)
    for net in ROWS:
        refresh(c, net)
    level = 15
    for i in range(BITS + 1):       # a comparator hands its input level on to the next bit
        level = refresh(c, f"N.{i}", f"Cc{i - 1}", level, f"Cc{i}")
    return c


def spread(c, net, links, start, level):
    """{cell: level} from the source cells `start`, and the cell each level comes from."""
    levels, back, todo = {}, {}, []
    for s in start:
        levels[s] = level
        todo.append(s)
    while todo:
        todo.sort(key=lambda q: levels[q])
        p = todo.pop()
        for q in links[p]:
            if q in c.refresh:
                travel = c.refresh[q][1]
                if add(p, travel) != q:
                    continue
                q, new, via = add(q, travel), 15, q
                back[via] = p
            else:
                new, via = levels[p] - 1, p
            if new > levels.get(q, 0):
                levels[q], back[q] = new, via
                todo.append(q)
    return levels, back


def needed(c, name):
    """Least level at the input of a part so that its output still does its work. Only
    comparators pass a weak level on; everything else starts again at 15."""
    part, spot = c.parts[name]
    if part.kind != "comparator":
        return 1
    if name in CHAIN:      # enough to reach the place for a repeater in the next bit
        return CARRY
    net, first = part.outputs[0], add(spot.pos, spot.travel)
    links, far, todo, need = c.links(net), {first: 1}, [first], 1
    for p in todo:       # the list grows: distance to every cell before the next repeater
        for q in links[p]:
            if q in c.refresh:
                if add(p, c.refresh[q][1]) == q:
                    need = max(need, far[p])
            elif q not in far:
                far[q] = far[p] + 1
                todo.append(q)
    for m, cells, role, n in c.pins():
        near = [far[q] for q in cells if q in far]
        if m == net and role != "out" and near:
            need = max(need, min(near) + (needed(c, n) if role == "in" else 1) - 1)
    return need


def allowed(c, name):
    """Most level at the rear of a comparator that its side input still stops. A rest that dies
    on the dust behind the comparator does no harm."""
    part, spot = c.parts[name]
    if part.kind != "comparator" or part.amp:
        return 15
    ends = {role: [(m, cells) for m, cells, r, n in c.pins() if n == name and r == role] for role in ("side", "out")}
    net, cells = ends["side"][0]
    links = c.links(net)
    side = min(max(spread(c, net, links, [q for q in start if q in links], 15)[0].get(q, 0) for q in cells)
               for m, start, role, _ in c.pins() if m == net and role == "out")
    net, out = ends["out"][0]
    levels, _ = spread(c, net, c.links(net), out, 15)
    path = min(15 - max(levels.get(q, 0) for q in sink)
               for m, sink, role, _ in c.pins() if m == net and role != "out")
    return side + path


def refresh(c, net, weak=None, level=15, watch=None):
    """Turn dust into repeaters until every source alone reaches every part of the net.
    weak: a part whose output has only `level`. Returns the lowest level at part `watch`."""
    links, seen = c.links(net), 15
    ends = [([q for q in cells if q in links], role, name) for m, cells, role, name in c.pins() if m == net]
    pins = {q for cells, *_ in ends for q in cells}
    sinks = [(cells, needed(c, name) if role == "in" else 1, name, allowed(c, name) if role == "in" else 15) for cells, role, name in ends if role != "out"]
    for start, role, source in ends:
        if role != "out":
            continue
        while True:
            levels, back = spread(c, net, links, start, level if source == weak else 15)
            dark = next(((cells, need) for cells, need, *_ in sinks if cells and
                         max(levels.get(q, 0) for q in cells) < need and reaches(c, links, start, cells)), None)
            if not dark:
                break
            spots = [q for q in levels if q not in pins and q not in c.refresh and levels[q] >= 1
                     and len(links[q]) == 2 and q in back
                     and add(q, travel_of(back[q], q)) in links[q]
                     and reaches(c, links, [add(q, travel_of(back[q], q))], dark[0], {q})]
            if not spots:
                raise ValueError(f"{net}: no place for a repeater")
            for best in sorted(spots, key=lambda q: levels[q]):
                c.refresh[best] = net, travel_of(back[best], best)
                new, _ = spread(c, net, links, start, level if source == weak else 15)
                if all(max(new.get(q, 0) for q in cells) <= most for cells, _, _, most in sinks if cells) \
                        and all(reaches(c, links, a, b) for a, role, _ in ends if role == "out"
                                for b, *_ in sinks if a and b and reaches(c, links, a, b, blind=True)):
                    break
                del c.refresh[best]
            else:
                raise ValueError(f"{net}: no place for a repeater that suits all sources")
        for cells, _, name, _ in sinks:
            if name == watch and cells:
                seen = min(seen, max(levels.get(q, 0) for q in cells))
    return seen


def travel_of(p, q):
    return next((d for d in DIRS if add(p, d) == q), "north")


def reaches(c, links, start, goal, without=(), blind=False):
    """blind: as if there were no repeaters"""
    seen, todo = set(start), list(start)
    while todo:
        p = todo.pop()
        for q in links[p]:
            against = any(r in c.refresh and add(p, c.refresh[r][1]) != q for r in (p, q))
            if q in seen or q in without or against and not blind:
                continue
            seen.add(q)
            todo.append(q)
    return bool(seen & set(goal))


def build():
    """Returns (grid, inputs, outputs); ports are {name: (cell, travel direction)}."""
    c, grid = circuit(), Grid()
    c.build(grid)
    (west, _, _), (east, _, _) = grid.bounds()
    live = [x for (x, _, _), (kind, _) in grid.cells.items() if kind in ACTIVE]
    for x in {min(west, min(live) - 1), max(east, max(live) + 1)}:
        grid.solid((x, 0, 0))       # the outer columns belong to the box: nothing else goes there
    ports = {"in": {}, "out": {}}
    for name, (part, spot) in c.parts.items():
        if part.kind in ports:
            ports[part.kind][name] = spot.pos, spot.travel
    return grid, ports["in"], ports["out"]


if __name__ == "__main__":
    grid, inputs, outputs = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = HERE / "alu.schem"
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
