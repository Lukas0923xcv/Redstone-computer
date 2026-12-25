"""Joins modules, wiring and panel, and runs the result in lockstep with the emulator.

    python -m console.computer console/programs/pong.asm -o pong.schem   the whole computer
    python -m console.computer prog.asm --rom rom.schem                  only its ROM
    python -m console.computer prog.asm --steps 300                      compare with the emulator

Both files have the same paste position, so the ROM file replaces the program of a computer
that is already in the world.
"""
import argparse
import json
from functools import lru_cache
from pathlib import Path

from rsc.assembler import AsmError, assemble
from rsc.blocks import DIRS, Grid
from rsc.sim import Sim

from . import arch, isa, panel, timing
from .emulator import Machine
from .floorplan import FLOOR, PLAN, Layout, part, router

MODULES = Path(__file__).resolve().parent / "modules"
CONTROLS = ["ADD", "SUB", "AND", "OR", "XOR", "SHR", "CE", "FE", "RWE", "MRE", "MWE", "PIX", "SET",
            "CLR", "HALT", "SHORT", "LONG"]
SHORT = {"NOP", "LDI", "IN", "JMP", "JK", "BZ", "BC", "BN", "HLT"}
SUM_IDLE = {"JMP", "JK", "HLT", "BN"}   # the ALU goes on adding, nothing uses D
ERASED = 75      # rt after P2 by which the second write of a MOVE must show on the lamps
KEYS_SEEN = 24   # rt after P2 from which a press only counts for the P2 after it


@lru_cache(None)
def layout():
    return Layout({n: tuple(p) for n, p in json.loads(PLAN.read_text()).items()})


@lru_cache(None)
def wires():
    return router(layout())


@lru_cache(None)
def spacing():
    """Clock spacing from the measured module delays and the routed wires."""
    return {k: timing.spacing(v) for k, v in timing.constraints(timing.Wires(wires())).items()}


def settled(grid):
    with Sim(grid) as sim:
        return sim.settled_grid()


@lru_cache(None)
def wiring():
    return settled(wires().build())


def oriented(name, grid):
    """A freshly generated module, turned and moved like the delivered one."""
    x, z, turns, flip = layout().place[name]
    g = (grid.mirrored() if flip else grid).rotated(turns)
    lo, hi = g.bounds()
    if tuple(b - a + 1 for a, b in zip(lo, hi)) != part(name, turns, flip)[2]:
        raise ValueError(f"{name} does not have the size of its schematic")
    out = Grid()
    out.paste(g, tuple(-v for v in lo))
    return out


def corner(name):
    x, z, _, _ = layout().place[name]
    return x, FLOOR, z


def rom_part(words):
    from .modules.rom.generate import build as rom
    return oriented("rom", settled(rom(words)[0]))


@lru_cache(None)
def clock_part():
    from .modules.clock.generate import build as clock
    grid, ins, outs = clock(spacing())
    ports = {n: c for n, (c, _) in {**ins, **outs}.items()}
    if ports != {n: tuple(c) for n, (c, _) in
                 json.loads((MODULES / "clock" / "ports.json").read_text()).items()}:
        raise ValueError(f"the clock needs another box for {spacing()}, plan the floor again")
    return oriented("clock", settled(grid))


def build(words):
    """(grid with its corner at (0, 0, 0), offset added to layout coordinates)"""
    g = Grid()
    g.paste(wiring())
    for name in layout().place:
        if name == "rom":
            grid = rom_part(words)
        elif name == "clock":
            grid = clock_part()
        else:
            _, _, turns, flip = layout().place[name]
            grid = part(name, turns, flip)[0]
        g.paste(grid, corner(name))
    g.paste(panel.build(*layout().panel())[0])
    shift = tuple(-v for v in g.bounds()[0])
    out = Grid()
    out.paste(g, shift)
    return out, shift


def rom_only(words):
    _, shift = build(words)
    out = Grid()
    out.paste(rom_part(words), tuple(a + b for a, b in zip(corner("rom"), shift)))
    return out


def expected(m):
    """Every net between modules that matters while the instruction at m.pc is settled, just before P1."""
    word = m.rom[m.pc]
    name, rd, ra, rb = isa.fields(word)
    a, b = m.regs[ra], m.regs[rb]
    probe = Machine(m.rom, list(m.regs), list(m.ram), m.pc, m.z, m.c, m.keys)
    if name in isa.ALU:
        probe.rom[m.pc] = word & ~(7 << 9) | 1 << 9
        probe.step()
        d = probe.regs[1]
    elif name in isa.PIXEL:
        d = a + b & 255
    elif name in ("LD", "ST"):
        d = a >> 1
    else:
        d = {"LDI": word & 255, "IN": m.keys}.get(name, 0)
    out = {op: int(name == op) for op in ("SUB", "AND", "OR", "XOR")}
    pixel = name in isa.PIXEL
    out |= {"ADD": int(name == "ADD" or pixel or name in SUM_IDLE), "SHR": int(name in ("SHR", "LD", "ST")), "CE": int(name == "ADD"),
            "FE": int(name in isa.FLAGS), "RWE": int(name in isa.WRITES_RD),
            "MRE": int(name == "LD"), "MWE": int(name == "ST"), "PIX": int(pixel),
            "SET": int(pixel and word & 1), "CLR": int(pixel and word >> 1 & 1),
            "HALT": int(name == "HLT"), "SHORT": int(name in SHORT),
            "LONG": int(pixel or name in ("LD", "ST")), "Z": m.z, "C": m.c, "KP": int(m.keys > 0)}
    for bus, value, width in (("PC", m.pc, 7), ("I", word, 16), ("A", a, 8), ("B", b, 8), ("D", d, 8)):
        if bus != "D" or name not in SUM_IDLE:
            out |= {f"{bus}{i}": value >> i & 1 for i in range(width)}
    return out


class Mismatch(AssertionError):
    pass


class Console:
    """A build in the simulator next to the emulator running the same ROM."""

    def __init__(self, words, grid=None, **kw):
        built, shift = build(words)
        self.grid, self.model = grid or built, Machine(words)
        self.sim = Sim(self.grid, **{"redpiler": True, **kw})
        self.time = self.last_p2 = 0
        self.instructions, self.after_move, self.waiting = 0, False, []

        def move(c):
            return tuple(a + b for a, b in zip(c, shift))

        pins, routed = layout().all_pins(), wires()

        def front(pin):
            cell, outward = pins[pin]
            if outward is None:
                return move(cell)
            return move(tuple(a + b for a, b in zip(cell, DIRS[outward])))

        self.cells = {}
        for net, drivers, sinks in arch.nets():
            self.cells[net] = [front(s) for s in sinks]
        # P1 is watched where it reaches the W latch, when D is due.
        self.p1 = front(("regfile", "P1"))
        self.p2 = front(("screen", "P2"))
        self.driven = {n: [front(p) for p in d] for n, d, _ in arch.nets()}
        self.delays = {n: routed.delays(n) for n in routed.nets}
        _, _, buttons, lamp = panel.build(*layout().panel())
        self.buttons = {n: move(c) for n, c in buttons.items()}
        self.run_lamp = move(lamp)
        self.lamps = [[[move(c) for c in cells] for cells in row] for row in self.lamp_cells()]

    @staticmethod
    def lamp_cells():
        """lamps[y][x] = cells of a pixel, in layout coordinates. The screen is never turned."""
        from .modules.screen.generate import build as screen
        from .modules.screen.generate import pixel_lamps
        lo = screen()[0].bounds()[0]
        return [[[tuple(c - a + b for c, a, b in zip(cell, lo, corner("screen")))
                  for cell in pixel_lamps(x, y)] for x in range(16)] for y in range(16)]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sim.close()

    def tick(self, n=1):
        self.sim.tick(n)
        self.time += n

    def press(self, button):
        self.sim.use(self.buttons[button])

    def picture(self):
        """The 32 bytes the lamps show, or None in a byte whose lamps disagree within a pixel."""
        flat = [c for row in self.lamps for cells in row for c in cells]
        levels = iter(self.sim.get(flat))
        out = []
        for row in self.lamps:
            bits = [{next(levels) > 0 for _ in cells} for cells in row]
            for half in (bits[:8], bits[8:]):
                out.append(None if any(len(b) > 1 for b in half)
                           else sum(1 << i for i, b in enumerate(half) if True in b))
        return out

    def wrong(self):
        want, bad = expected(self.model), []
        cells = [(n, c) for n in want for c in self.cells.get(n, ())]
        for (n, c), level in zip(cells, self.sim.get([c for _, c in cells])):
            if (level > 0) != bool(want[n]):
                bad.append(f"{n} at {c} is {int(level > 0)}, expected {want[n]}")
        if not (self.after_move and self.time - self.last_p2 < ERASED):
            seen = self.picture()
            bad += [f"screen byte {i} is {a}, expected {b}"
                    for i, (a, b) in enumerate(zip(seen, self.model.ram)) if a != b]
        return bad

    def until(self, cell, limit=400):
        """Tick until the cell switches on."""
        for _ in range(limit):
            before, = self.sim.get([cell])
            self.tick()
            after, = self.sim.get([cell])
            if after and not before:
                return
        raise Mismatch(f"no pulse at {cell} within {limit} rt, instruction {self.instructions}, "
                       f"PC {self.model.pc}")

    def step(self, press=None):
        """From one P1 to the next. press: name of a key to push after this P2."""
        m = self.model
        self.until(self.p1)
        if bad := self.wrong():
            raise Mismatch(f"instruction {self.instructions + 1}, {isa.disassemble(m.rom[m.pc])} at "
                           f"{m.pc}, {self.time} rt:\n  " + "\n  ".join(bad[:15]))
        self.until(self.p2)
        self.last_p2 = self.time
        self.after_move = isa.fields(m.rom[m.pc])[0] == "MOVE" and not m.pixel(
            m.regs[m.rom[m.pc] >> 6 & 7] + m.regs[m.rom[m.pc] >> 3 & 7] & 255)
        m.step()
        self.instructions += 1
        # A press is stored at once, but the outputs take it over at the next P2.
        for k in self.waiting:
            m.press(k)
        self.waiting = []
        if press is not None:
            self.tick(KEYS_SEEN)
            self.press(f"KEY{press}")
            if not m.keys >> press & 1:   # else it merges with the press that still waits
                self.waiting.append(press)

    def run(self, steps, presses=lambda n, m: None):
        """START, then compare up to `steps` instructions. Returns the number done."""
        self.press("START")
        while self.instructions < steps:
            if isa.fields(self.model.rom[self.model.pc])[0] == "HLT":
                self.halt()
                break
            self.step(presses(self.instructions, self.model))
        return self.instructions

    def reset(self, settle=400):
        """RESET, at any moment. The emulator starts over too."""
        self.press("RESET")
        self.tick(settle)
        if any(seen := self.picture()) or self.sim.get([self.run_lamp])[0]:
            raise Mismatch(f"after RESET: screen {seen}, RUN lamp {self.sim.get([self.run_lamp])[0]}")
        self.model = Machine(self.model.rom)
        self.instructions, self.after_move, self.waiting = 0, False, []

    def halt(self):
        for _ in range(300):
            before, = self.sim.get([self.p1])
            self.tick()
            if self.sim.get([self.p1])[0] and not before:
                raise Mismatch("P1 after HLT")
        if self.sim.get([self.run_lamp])[0]:
            raise Mismatch("the RUN lamp is still on after HLT")
        if (seen := self.picture()) != self.model.ram:
            raise Mismatch(f"screen after HLT is {seen}, expected {self.model.ram}")
        self.model.step()


def main():
    ap = argparse.ArgumentParser(description="Build the game computer with a program in its ROM.")
    ap.add_argument("source")
    ap.add_argument("-o", "--output", help="write the whole computer")
    ap.add_argument("--rom", metavar="FILE", help="write only the ROM")
    ap.add_argument("--steps", type=int, default=200, help="instructions to compare")
    a = ap.parse_args()
    try:
        words = assemble(Path(a.source).read_text(), isa)
    except (AsmError, OSError) as e:
        ap.exit(1, f"{e}\n")
    if a.rom:
        rom_only(words).save(a.rom)
        print(a.rom, f"{len(words)} of {isa.ROM_WORDS} words")
    if a.output:
        grid = settled(build(words)[0])
        grid.save(a.output)
        print(a.output, "size", tuple(b - a + 1 for a, b in zip(*grid.bounds())), "blocks", len(grid.cells))
    if a.rom or a.output:
        return
    with Console(words) as c:
        print(c.run(a.steps), "instructions match the emulator,", c.time, "rt")


if __name__ == "__main__":
    main()
