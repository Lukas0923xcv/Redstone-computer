"""Tests of modules/display/display.schem, the file that is delivered.

Run: python -m pytest tests/test_display.py -n 4
"""
import functools
import random
from pathlib import Path

import mcschematic
import pytest

from modules.display import generate, logic
from rsc import arch
from rsc.blocks import ALLOWED, Grid
from rsc.sim import Bench, Sim

SCHEM = Path(generate.__file__).with_name("display.schem")
PORTS = generate.ports()
LAMPS = generate.lamps()
PULSE = arch.PULSE
SETUP = arch.budget("display", "V, OUTE", "value latch")
HOLD = arch.budget("display", "P2", "value latch")
LAMP_BUDGET = arch.budget("display", "P2", "lamps")
IDLE = dict.fromkeys(PORTS, 0)

# Independent of logic.py: the digits as they have to look from the west.
FONT = """
 ### ,     , ### , ### ,     , ### , ### , ### , ### , ### ,
#   #,    #,    #,    #,#   #,#    ,#    ,    #,#   #,#   #,
#   #,    #,    #,    #,#   #,#    ,#    ,    #,#   #,#   #,
#   #,    #,    #,    #,#   #,#    ,#    ,    #,#   #,#   #,
     ,     , ### , ### , ### , ### , ### ,     , ### , ### ,
#   #,    #,#    ,    #,    #,    #,#   #,    #,#   #,    #,
#   #,    #,#    ,    #,    #,    #,#   #,    #,#   #,    #,
#   #,    #,#    ,    #,    #,    #,#   #,    #,#   #,    #,
 ### ,     , ### , ### ,     , ### , ### ,     , ### , ### ,
"""
GLYPH = [tuple(row.split(",")[d] for row in FONT.strip("\n").splitlines()) for d in range(10)]
GLYPH_OF = {" ": ("     ",) * 9} | {str(d): g for d, g in enumerate(GLYPH)}


@functools.cache
def delivered():
    """The schematic file as a Grid."""
    g = Grid()
    s = mcschematic.MCSchematic(str(SCHEM)).getStructure()
    palette = {i: state for state, i in s.getBlockPalette().items()} \
        if isinstance(next(iter(s.getBlockPalette())), str) else s.getBlockPalette()
    for pos, i in s.getBlockStates().items():
        text = palette[i] if isinstance(i, int) else i
        name, _, props = text.split("{")[0].removeprefix("minecraft:").partition("[")
        if name == "air":
            continue
        props = dict(p.split("=") for p in props.rstrip("]").split(",")) if props else {}
        g.cells[tuple(pos)] = (name, {"power": props["power"]} if name == "redstone_wire" else props)
    return g


def picture(value):
    return tuple("|".join(GLYPH_OF[c][row] for c in str(value).rjust(3)) for row in range(9))


class Display(Bench):
    def __init__(self, grid=None, **kw):
        cells = {(k, s, i): (p, None) for (k, s), ps in LAMPS.items() for i, p in enumerate(ps)}
        super().__init__(grid or delivered(), PORTS, cells, **kw)

    def pins(self, **pins):
        """Switch inputs without letting time pass."""
        for name, bit in pins.items():
            if self.state[name] != bit:
                self.state[name] = bit
                self.sim.use(self.levers[name])

    def value(self, v):
        self.pins(**{f"V{i}": v >> i & 1 for i in range(8)})

    def show(self):
        return self.decode(dict(zip(self.outputs, self.sim.get(self.outputs.values()))))

    @staticmethod
    def decode(levels):
        rows = [[" "] * 17 for _ in range(9)]
        for row in rows:
            row[5] = row[11] = "|"
        for (k, s, i), level in levels.items():
            _, y, z = LAMPS[k, s][i]
            if level:
                rows[8 - y + generate.PANEL_Y][6 * k + z - generate.PANEL_Z - generate.PITCH * k] = "#"
        return tuple("".join(r) for r in rows)

    def out(self, v):
        """One OUT instruction with everything settled in between."""
        self.value(v)
        self.pins(OUTE=1)
        self.sim.settle()
        self.pins(P2=1)
        self.sim.tick(PULSE)
        self.pins(P2=0)
        self.sim.settle()


def show_all(values, **kw):
    """Write the values one after the other; {value: wrong picture} and the largest delay."""
    ops = []
    for v in values:
        ops += [{**{f"V{i}": v >> i & 1 for i in range(8)}, "OUTE": 1}, {"P2": 1}, {"P2": 0},
                {**{f"V{i}": ~v >> i & 1 for i in range(8)}}]
    with Display(**kw) as d:
        res = d.run(ops)
        burnout = 0 if kw.get("redpiler") else d.sim.burnout()
    wrong, delay = {}, 0
    for n, v in enumerate(values):
        after = [Display.decode(res[4 * n + k][0]) for k in (1, 2, 3)]
        delay = max(delay, res[4 * n + 1][1])
        if after != [picture(v)] * 3:
            wrong[v] = after
    return wrong, delay, burnout


@pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_all_256_values_everywhere(redpiler, turns, origin):
    wrong, delay, burnout = show_all(range(256), origin=origin, turns=turns, redpiler=redpiler)
    assert wrong == {}
    assert delay <= LAMP_BUDGET and burnout < 8


@pytest.mark.parametrize("seed", range(4))
def test_random_order(seed):
    rng = random.Random(seed)
    values = [rng.randrange(256) for _ in range(1000)] + [0, 255] * 20
    wrong, delay, burnout = show_all(values)
    print(f"\nP2 to lamps, slowest of {len(values)} random changes: {delay} rt, burnout count {burnout}")
    assert wrong == {} and delay <= LAMP_BUDGET and burnout < 8


@pytest.mark.parametrize("part", range(8))
def test_every_change_of_value(part):
    """All 65,280 ordered pairs of different values, for the worst delay."""
    values = [v for a in range(256) for b in range(a) if (a + b) % 8 == part for v in (a, b, a)]
    wrong, delay, _ = show_all(values, redpiler=True)
    print(f"\nP2 to lamps, slowest change in part {part}: {delay} rt")
    assert wrong == {} and delay <= LAMP_BUDGET


@pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
def test_setup_and_hold_at_the_budget(redpiler):
    """Inputs are right only from SETUP before P2 rises until HOLD after it falls."""
    rng = random.Random(5)
    with Display(redpiler=redpiler) as d:
        shown = 0
        for n in range(400):
            v = rng.choice([rng.randrange(256), 0, 255])
            take = rng.randrange(2)
            d.value(v ^ 255)
            d.pins(OUTE=1 - take)
            d.sim.settle()
            d.value(v)
            d.pins(OUTE=take)
            d.sim.tick(SETUP)
            d.pins(P2=1)
            d.sim.tick(PULSE)
            d.pins(P2=0)
            d.sim.tick(HOLD)
            d.value(v ^ 255)
            d.pins(OUTE=1 - take)
            d.sim.settle()
            shown = v if take else shown
            assert d.show() == picture(shown), (n, v, take)


@pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
def test_reset(redpiler):
    """RST clears whatever V, OUTE and P2 do, and the 0 stays after RST falls."""
    rng = random.Random(6)
    slowest = 0
    with Display(redpiler=redpiler) as d:
        for n in range(150):
            d.out(rng.choice([255, rng.randrange(1, 256)]))
            d.value(rng.choice([255, rng.randrange(256)]))
            d.pins(OUTE=rng.randrange(2))
            d.sim.settle()
            if n % 3 == 0:  # reset in the middle of a write
                d.pins(P2=1)
                d.sim.tick(rng.randrange(PULSE))
            d.pins(RST=1)
            if d.state["P2"]:
                d.sim.tick(PULSE)
                d.pins(P2=0)
            ticks, changes = d.sim.settle(d.outputs.values())
            slowest = max(slowest, *changes)
            assert d.show() == picture(0)
            d.pins(RST=0)
            _, changes = d.sim.settle(d.outputs.values())
            assert max(changes) == 0 and d.show() == picture(0)
    print(f"\nRST to lamps: {slowest} rt")


def test_measured_latch_timing():
    """Smallest setup and hold that still work, for the report. The budget is 6 rt each."""
    def works(setup, hold):
        with Display() as d:
            for v, take in [(255, 1), (0, 1), (170, 1), (85, 1), (85, 0), (255, 0)]:
                d.value(v ^ 255)
                d.pins(OUTE=1 - take)
                d.sim.settle()
                before = d.show()
                d.value(v)
                d.pins(OUTE=take)
                d.sim.tick(setup)
                d.pins(P2=1)
                d.sim.tick(PULSE)
                d.pins(P2=0)
                d.sim.tick(hold)
                d.value(v ^ 255)
                d.pins(OUTE=1 - take)
                d.sim.settle()
                if d.show() != (picture(v) if take else before):
                    return False
        return True

    setup = next(s for s in range(12) if all(works(t, 20) for t in range(s, 12)))
    hold = next(h for h in range(12) if all(works(20, t) for t in range(h, 12)))
    print(f"\nminimum setup {setup} rt, minimum hold {hold} rt")
    assert setup <= SETUP and hold <= HOLD


def test_value_reaches_the_latch_before_it_opens():
    """Setup in the strict sense: the latch input is final SETUP after a change of V."""
    probes = {f"d{i}": ((x, 1, generate.Z + 2), None) for i, x in enumerate(generate.COLUMN)}
    with Bench(delivered(), PORTS, probes) as b:
        b.sim.settle()
        for i in range(8):
            for bit in (1, 0):
                b.sim.use(b.levers[f"V{i}"])
                _, last = b.sim.settle([p for p, _ in probes.values()])
                assert 0 < last[i] <= SETUP
                assert all(t == 0 for k, t in enumerate(last) if k != i)


def test_interface():
    """Box, port cells and port repeaters are those of rsc/arch.py."""
    g, module = delivered(), arch.DISPLAY
    lo, hi = g.bounds()
    assert lo == (0, 0, 0) and all(h < s for h, s in zip(hi, module.size))
    assert {name for name, _ in g.cells.values()} <= ALLOWED
    for cell, travel in PORTS.values():
        name, props = g.cells[cell]
        assert travel == "south" and cell[2] == 0
        assert (name, props["facing"], props["delay"]) == ("repeater", "north", "1")
    face = {p for p in g.cells if p[2] == 0}
    ports = {c for c, _ in PORTS.values()}
    assert face == ports | {(x, y - 1, z) for x, y, z in ports}
    assert {p for p, (n, _) in g.cells.items() if n == "redstone_lamp"} == \
        {p for ps in LAMPS.values() for p in ps}
    assert all(p[0] == 0 for ps in LAMPS.values() for p in ps)


def test_file_is_the_generated_circuit_at_rest():
    built, _ = generate.build()
    with Sim(built) as sim:
        settled = sim.settled_grid()
    assert settled.cells.keys() == delivered().cells.keys()
    for pos in settled.cells:
        assert settled.state(pos).split("{")[0] == delivered().state(pos).split("{")[0], pos
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
    with Display() as d:
        assert d.sim.init_ticks == 0 and d.show() == picture(0)


def suspects():
    """Parts without which some value must look wrong: latch, output torches, lamp drivers."""
    g, rng = delivered(), random.Random(7)
    kind = lambda p: g.cells[p][0]
    latch = [(x, 1, generate.Z + 3) for x in generate.COLUMN]
    drivers = [p for p in g.cells if p[0] == 1 and kind(p) == "repeater"]
    levels = {corner[1] + 2 for _, corner in generate.STAGES.values()}
    taps = sorted(p for p in g.cells if p[1] in levels and p[2] > generate.Z + 5
                  and kind(p) == "redstone_wall_torch")
    return latch + sorted(drivers) + rng.sample(taps, 25)


@pytest.mark.parametrize("part", range(4))
def test_missing_parts_are_noticed(part):
    """Control: the value test has to fail for a broken display."""
    for p in suspects()[part::4]:
        broken = Grid()
        broken.cells = {q: c for q, c in delivered().cells.items() if q != p}
        assert show_all(range(256), grid=broken, redpiler=True)[0], f"removing {p} went unnoticed"


def test_logic_tables():
    """The minimised logic alone, for every value, against decimal arithmetic."""
    stages = {k: (n, logic.minimise(n, rows)) for k, (n, rows) in logic.tables().items()}
    for v in range(256):
        sig = {f"v{i}": v >> i & 1 for i in range(8)}
        for names, outputs in stages.values():
            sig |= {o: int(any(all(sig[n] == b for n, b in t.items()) for t in terms))
                    for o, terms in outputs.items()}
        digits = str(v).rjust(3)
        for prefix, c in (("t", digits[1]), ("u", digits[2])):
            want = logic.SEGMENTS[int(c)] if c != " " else ""
            assert "".join(s for s in "abcdefg" if sig[prefix + s]) == want
        assert (sig["hb"], sig["hc"], sig["h2"]) == {" ": (0, 0, 0), "1": (1, 1, 0), "2": (1, 0, 1)}[digits[0]]
