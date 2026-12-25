"""Modules, ports, delay budgets and nets of the game computer. Changing this file is an
interface change: write the proposal to console/INTERFACE_CHANGES.md, the lead decides.

A module picks the x position and the face of each of its ports itself (see ARCHITECTURE.md),
so there are no coordinates here. Delays are in redstone ticks, port repeaters included.
"""
from dataclasses import dataclass, field

PULSE = 5     # width of P1, P2 and P3 at the clock's ports, rt
B8 = range(8)
OPS = ["ADD", "SUB", "AND", "OR", "XOR", "SHR"]


def bus(name, bits):
    return [f"{name}{i}" for i in bits]


@dataclass
class Module:
    name: str
    size: tuple          # largest box x, y, z; smaller is better
    ins: list
    outs: list
    arcs: list = field(default_factory=list)   # (from, to, max rt, meaning)


CLOCK = Module("clock", (36, 24, 32),
    ["START", "RESET", "HALT", "SHORT", "LONG"], ["P1", "P2", "P3", "RST", "RUN"],
    [("HALT, SHORT, LONG", "phase gate", 3, "stable this long before the P1 that a SHORT cycle would have")])
PC = Module("pc", (48, 16, 40),
    ["P1", "P3", "RST", "Z", "C", "KP", "KI0", "KI1", *bus("I", [*range(7), 8, 12, 13, 14, 15])],
    bus("PC", range(7)),
    [("P3", "PC", 6, "rising P3 to stable PC"),
     ("I, Z, C, KP, KI", "next-PC latch", 14, "setup before P1 rises"),
     ("PC", "next-PC latch", 24, "PC + 1 ready, setup before P1 rises"),
     ("P1", "next-PC latch", 5, "falling P1 to closed latch"),
     ("RST", "PC", 24, "RST = 1 to PC = 0")])
ROM = Module("rom", (72, 32, 48), bus("A", range(7)), bus("I", range(16)),
    [("A", "I", 14, "address to stable instruction")])
CONTROL = Module("control", (56, 20, 40),
    [*bus("I", [*B8, 8, 12, 13, 14, 15]), *bus("KEY", range(4)), "P2", "RST"],
    [*OPS, "CE", "FE", "RWE", "MRE", "MWE", "PIX", "SET", "CLR", "HALT", "SHORT", "LONG",
     "KP", "KI0", "KI1", *bus("D", B8)],
    [("I", "every output", 9, "instruction to stable controls and D"),
     ("P2", "KP, KI, D", 16, "rising P2 to the last change of the key signals"),
     ("RST", "KP", 24, "RST = 1 to no key pending")])
REGFILE = Module("regfile", (68, 24, 48),
    [*bus("RA", range(3)), *bus("RB", range(3)), *bus("RD", range(3)), "RWE", "INH", "MRE",
     "P1", "P2", "RST", *bus("D", B8), *bus("M", B8)],
    [*bus("A", B8), *bus("B", B8), *bus("W", B8)],
    [("RA, RB", "A, B", 14, "register number to stable value"),
     ("P1", "W", 4, "rising P1 to stable W"),
     ("D", "W latch", 2, "setup before P1 rises"),
     ("P1", "W latch", 5, "falling P1 to closed latch"),
     ("M, MRE, W", "registers", 8, "setup before P2 rises"),
     ("RD, RWE, INH", "registers", 8, "setup before P2 rises"),
     ("P2", "registers", 11, "falling P2 to closed registers; hold RD, RWE, INH, M that long"),
     ("P2", "A, B", 18, "rising P2 to stable new values"),
     ("RST", "A, B", 40, "RST = 1 to all registers 0")])
ALU = Module("alu", (72, 24, 48),
    [*bus("A", B8), *bus("B", B8), *OPS, "CE", "FE", "HIT", "P1", "P2", "RST"],
    [*bus("D", B8), "Z", "C"],
    [("A, B, operation", "D", 24, "operands to stable result"),
     ("A, B, operation", "flag capture latch", 28, "setup before P1 rises"),
     ("P1", "flag capture latch", 5, "falling P1 to closed latch"),
     ("HIT, FE", "flag latch", 4, "setup before P2 rises"),
     ("P2", "flag latch", 5, "falling P2 to closed latch"),
     ("P2", "Z, C", 8, "rising P2 to stable flags"),
     ("RST", "Z, C", 24, "RST = 1 to Z = C = 0")])
SCREEN = Module("screen", (56, 48, 48),
    [*bus("W", B8), *bus("A", B8), *bus("B", B8), "MRE", "MWE", "PIX", "SET", "CLR",
     "P1", "P2", "RST"],
    [*bus("M", B8), "HIT", "INH"],
    [("W, PIX, SET, CLR", "HIT, INH", 26, "address to hit"),
     ("W, MRE", "M", 26, "address to loaded byte"),
     ("W, B, MWE", "pixel latches", 26, "setup before P2 rises"),
     ("P2", "pixel latches", 14, "falling P2 to closed latches; hold W, B, MWE, PIX, SET, CLR that long"),
     ("P1", "old position latch", 5, "falling P1 to closed latch; hold A, PIX, CLR that long"),
     ("P2", "old pixel cleared", 60, "rising P2 to the end of the second write of MOVE"),
     ("RST", "screen", 60, "RST = 1 to all pixels dark")])

MODULES = {m.name: m for m in (CLOCK, PC, ROM, CONTROL, REGFILE, ALU, SCREEN)}
PANEL_OUT = [*bus("KEY", range(4)), "START", "RESET"]   # buttons, placed by the lead


def nets():
    """[(net, [(module, port) drivers], [(module, port) sinks])]"""
    def single(name, src, *dsts):
        return name, [src], list(dsts)

    out = [
        single("P1", ("clock", "P1"), ("pc", "P1"), ("regfile", "P1"), ("alu", "P1"), ("screen", "P1")),
        single("P2", ("clock", "P2"), ("control", "P2"), ("regfile", "P2"), ("alu", "P2"), ("screen", "P2")),
        single("P3", ("clock", "P3"), ("pc", "P3")),
        single("RST", ("clock", "RST"), *((m, "RST") for m in ("pc", "control", "regfile", "alu", "screen"))),
        single("RUN", ("clock", "RUN"), ("panel", "RUN")),
        single("START", ("panel", "START"), ("clock", "START")),
        single("RESET", ("panel", "RESET"), ("clock", "RESET")),
        single("Z", ("alu", "Z"), ("pc", "Z")),
        single("C", ("alu", "C"), ("pc", "C")),
        single("HIT", ("screen", "HIT"), ("alu", "HIT")),
        single("INH", ("screen", "INH"), ("regfile", "INH")),
        single("RWE", ("control", "RWE"), ("regfile", "RWE")),
        single("MRE", ("control", "MRE"), ("regfile", "MRE"), ("screen", "MRE")),
    ]
    out += [single(s, ("control", s), ("clock", s)) for s in ("HALT", "SHORT", "LONG")]
    out += [single(s, ("control", s), ("pc", s)) for s in ("KP", "KI0", "KI1")]
    out += [single(s, ("control", s), ("screen", s)) for s in ("MWE", "PIX", "SET", "CLR")]
    out += [single(s, ("control", s), ("alu", s)) for s in (*OPS, "CE", "FE")]
    out += [single(s, ("panel", s), ("control", s)) for s in bus("KEY", range(4))]
    out += [single(f"PC{i}", ("pc", f"PC{i}"), ("rom", f"A{i}")) for i in range(7)]
    for i in range(16):
        dsts = [(m, f"I{i}") for m in ("pc", "control") if f"I{i}" in MODULES[m].ins]
        dsts += [("regfile", f"{r}{i - low}") for r, low in (("RB", 3), ("RA", 6), ("RD", 9))
                 if low <= i < low + 3]
        out.append(single(f"I{i}", ("rom", f"I{i}"), *dsts))
    for i in B8:
        out.append(single(f"A{i}", ("regfile", f"A{i}"), ("alu", f"A{i}"), ("screen", f"A{i}")))
        out.append(single(f"B{i}", ("regfile", f"B{i}"), ("alu", f"B{i}"), ("screen", f"B{i}")))
        out.append(single(f"W{i}", ("regfile", f"W{i}"), ("screen", f"W{i}")))
        out.append(single(f"M{i}", ("screen", f"M{i}"), ("regfile", f"M{i}")))
        out.append((f"D{i}", [("alu", f"D{i}"), ("control", f"D{i}")], [("regfile", f"D{i}")]))
    return out


def budget(module, source, target):
    return next(a[2] for a in MODULES[module].arcs if a[0] == source and a[1] == target)
