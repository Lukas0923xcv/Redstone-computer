"""Phase spacing the wiring and the modules allow. Run: python -m console.timing [--budgets]

Times are in rt at the clock's output ports, P3 rises at 0. Wires only add whole repeaters, so
their delay is counted from the routed plan and is the same for both edges. The port repeaters
belong to the modules.
"""
import json
import sys
from functools import lru_cache
from pathlib import Path

from . import arch

HERE = Path(__file__).resolve().parent
FASTEST = 2   # least delay through any module: its two port repeaters
SLACK = 2     # so that nothing depends on the order within a tick
B8 = range(8)
# Arcs that arch.py has no budget for, with the value to assume until a module reports its own.
EXTRA = {("alu", "operation", "D off"): 12, ("control", "P2", "I hold"): 6,
         ("control", "I", "P2"): 11,
         ("screen", "P2", "HIT, INH hold"): 20, ("screen", "controls", "M, HIT, INH off"): 10,
         ("rom", "A", "first change of I"): 9,
         # Measured for the register file: 2 rt after P2 falls. M and W stay for the whole of P2.
         ("regfile", "P2", "RD, RWE, INH hold"): 2}


@lru_cache(None)
def delays(module):
    path = HERE / "modules" / module / "delays.json"
    if not path.exists():
        return {}
    found = json.loads(path.read_text())
    if "arcs" in found:
        found = found["arcs"]
    if isinstance(found, dict):   # {"from -> to": rt}
        return {tuple(k.split(" -> ")): v for k, v in found.items()}
    out = {}
    for d in found:
        key, rt = (d["from"], d["to"]), d.get("measured_rt", d.get("rt"))
        out[key] = max(out.get(key, rt), rt)
    return out


def budget(module, source, target):
    extra = EXTRA.get((module, source, target))
    return arch.budget(module, source, target) if extra is None else extra


def measured(module, source, target):
    found = delays(module).get((source, target))
    return budget(module, source, target) if found is None else found


class Wires:
    """Delay of every connection of a routed plan, by module and port at both ends."""

    def __init__(self, router):
        self.delay = {}
        for net, drivers, sinks in arch.nets():
            if net in router.nets:
                for (i, j), rt in router.delays(net).items():
                    self.delay[drivers[i], sinks[j]] = rt

    def __call__(self, src, port, dst, pin=None):
        return self.delay[(src, port), (dst, pin or port)]

    def bus(self, src, dst, ports, pick=max):
        """Slowest or fastest wire of a bus; ports are names or (output, input) pairs."""
        return pick(self(src, a, dst, b) for a, b in
                    ((p, p) if isinstance(p, str) else p for p in ports))


def constraints(w, D=measured):
    """{spacing: {constraint: least rt}}. P3-P1 values that start at P2 or end at the next P2 are
    given as functions of the other spacings, already evaluated."""
    b = arch.bus
    pulse = arch.PULSE
    p1 = {m: w("clock", "P1", m) for m in ("pc", "regfile", "alu", "screen")}
    p2 = {m: w("clock", "P2", m) for m in ("control", "regfile", "alu", "screen")}
    ctl_i = [f"I{i}" for i in (*B8, 8, 12, 13, 14, 15)]
    pc_i = [f"I{i}" for i in (*range(7), 8, 12, 13, 14, 15)]
    low = {"RB": 3, "RA": 6, "RD": 9}
    reg = {r: [(f"I{k + i}", f"{r}{i}") for i in range(3)] for r, k in low.items()}

    # -- P1 to P2, every instruction: capture latches are closed before P2 moves their input
    closed = {"W": pulse + p1["regfile"] + D("regfile", "P1", "W latch"),
              "flag capture": pulse + p1["alu"] + D("alu", "P1", "flag capture latch"),
              "next-PC": pulse + p1["pc"] + D("pc", "P1", "next-PC latch"),
              "old position": pulse + p1["screen"] + D("screen", "P1", "old position latch")}
    regs_move = p2["regfile"] + FASTEST
    keys_move = p2["control"] + FASTEST
    p12 = {
        "W into the registers": p1["regfile"] + D("regfile", "P1", "W")
            + D("regfile", "M, MRE, W", "registers") - p2["regfile"],
        "W latch closed before the registers open": closed["W"] - p2["regfile"],
        "W latch closed before the keys on D move": closed["W"] - keys_move
            - w.bus("control", "regfile", b("D", B8), min),
        "flag capture closed before the flags open": closed["flag capture"] - p2["alu"],
        "flag capture closed before the operands move": closed["flag capture"] - regs_move
            - w.bus("regfile", "alu", b("A", B8) + b("B", B8), min),
        "next-PC latch closed before the flags move": closed["next-PC"] - p2["alu"] - FASTEST
            - w.bus("alu", "pc", ["Z", "C"], min),
        "next-PC latch closed before the keys move": closed["next-PC"] - keys_move
            - w.bus("control", "pc", ["KP", "KI0", "KI1"], min),
        "old position closed before A moves": closed["old position"] - regs_move
            - w.bus("regfile", "screen", b("A", B8), min),
    }
    # -- P1 to P2 of LD, ST and the pixel instructions: through the screen and back
    at_screen = p1["regfile"] + D("regfile", "P1", "W") + w.bus("regfile", "screen", b("W", B8))
    hit = at_screen + D("screen", "W, PIX, SET, CLR", "HIT, INH")
    p12_long = {
        "row and data at the pixel latches":
            at_screen + D("screen", "W, B, MWE", "pixel latches") - p2["screen"],
        "loaded byte into the registers": at_screen + D("screen", "W, MRE", "M")
            + w.bus("screen", "regfile", b("M", B8)) + D("regfile", "M, MRE, W", "registers") - p2["regfile"],
        "HIT into the flag latch": hit + w("screen", "HIT", "alu")
            + D("alu", "HIT, FE", "flag latch") - p2["alu"],
        "INH into the registers": hit + w("screen", "INH", "regfile")
            + D("regfile", "RD, RWE, INH", "registers") - p2["regfile"],
    }

    # -- P2 to P3: everything is written before the next instruction arrives
    moves = w("clock", "P3", "pc") + FASTEST + w.bus("pc", "rom", [(f"PC{i}", f"A{i}") for i in range(7)], min) \
        + D("rom", "A", "first change of I")
    at_ctl = moves + w.bus("rom", "control", ctl_i, min)
    ctl = at_ctl + FASTEST
    regs_closed = pulse + p2["regfile"] + D("regfile", "P2", "registers")
    pixels_closed = pulse + p2["screen"] + D("screen", "P2", "pixel latches")
    controls_free = pulse + p2["regfile"] + D("regfile", "P2", "RD, RWE, INH hold")
    ab = moves + w.bus("rom", "regfile", reg["RA"] + reg["RB"], min) + FASTEST
    p23 = {
        "RD held for the registers": controls_free - moves - w.bus("rom", "regfile", reg["RD"], min),
        "RWE held for the registers": controls_free - ctl - w("control", "RWE", "regfile"),
        "registers closed before M or MRE moves": regs_closed - ctl
            - min(w("control", "MRE", "regfile"),
                  w("control", "MRE", "screen") + FASTEST + w.bus("screen", "regfile", b("M", B8), min)),
        "INH held for the registers": controls_free - ctl - FASTEST
            - w.bus("control", "screen", ["PIX", "SET", "CLR"], min) - w("screen", "INH", "regfile"),
        "flags closed before FE moves":
            pulse + p2["alu"] + D("alu", "P2", "flag latch") - ctl - w("control", "FE", "alu"),
        "pixels closed before B moves": pixels_closed - ab - w.bus("regfile", "screen", b("B", B8), min),
        "pixels closed before the controls move": pixels_closed - ctl
            - w.bus("control", "screen", ["MWE", "PIX", "SET", "CLR"], min),
        "keys cleared before the instruction moves": p2["control"] + D("control", "P2", "I hold") - at_ctl,
    }

    # -- P3 to P1
    pc = w("clock", "P3", "pc") + D("pc", "P3", "PC")
    instr = pc + w.bus("pc", "rom", [(f"PC{i}", f"A{i}") for i in range(7)]) + D("rom", "A", "I")
    dec = instr + w.bus("rom", "control", ctl_i) + D("control", "I", "every output")
    regs = instr + w.bus("rom", "regfile", reg["RA"] + reg["RB"]) + D("regfile", "RA, RB", "A, B")
    into_w = D("regfile", "D", "W latch") - p1["regfile"]
    next_pc = D("pc", "I, Z, C, KP, KI", "next-PC latch") - p1["pc"]
    alu_d = w.bus("alu", "regfile", b("D", B8))
    ops = dec + w.bus("control", "alu", [*arch.OPS, "CE"])
    gap12, gap12l = spacing(p12), spacing(p12_long | p12)
    gap23 = spacing(p23)

    second_write = p2["screen"] + D("screen", "P2", "old pixel cleared") - gap23
    short = {
        "second write of a MOVE before the next P1, from P2": second_write - p1["screen"],
        "second write of a MOVE before W moves, from P2": second_write - p1["regfile"] - FASTEST
            - w.bus("regfile", "screen", b("W", B8), min),
        "HALT, SHORT, LONG at the phase gate": dec + w.bus("control", "clock", ["HALT", "SHORT", "LONG"])
            + D("clock", "HALT, SHORT, LONG", "phase gate"),
        "immediate or keys into the W latch": dec + w.bus("control", "regfile", b("D", B8)) + into_w,
        "ALU off the D bus": ops + D("alu", "operation", "D off") + alu_d + into_w,
        "PC + 1 into the next-PC latch": pc + D("pc", "PC", "next-PC latch") - p1["pc"],
        "instruction into the next-PC latch": instr + w.bus("rom", "pc", pc_i) + next_pc,
        "new flags into the next-PC latch, from P2": p2["alu"] + D("alu", "P2", "Z, C")
            + w.bus("alu", "pc", ["Z", "C"]) + next_pc - gap23,
        "new keys into the next-PC latch, from P2": p2["control"] + D("control", "P2", "KP, KI, D")
            + w.bus("control", "pc", ["KP", "KI0", "KI1"]) + next_pc - gap23,
        "new keys into the W latch, from P2": p2["control"] + D("control", "P2", "KP, KI, D")
            + w.bus("control", "regfile", b("D", B8)) + into_w - gap23,
        "INH off before the next write, to P2": dec + w.bus("control", "screen", ["PIX", "SET", "CLR"])
            + D("screen", "controls", "M, HIT, INH off") + w("screen", "INH", "regfile")
            + D("regfile", "RD, RWE, INH", "registers") - p2["regfile"] - gap12,
        "M off before the next write, to P2": dec + w("control", "MRE", "screen")
            + D("screen", "controls", "M, HIT, INH off") + w.bus("screen", "regfile", b("M", B8))
            + D("regfile", "M, MRE, W", "registers") - p2["regfile"] - gap12,
        "IN or JK at the key latches, to P2": instr + w.bus("rom", "control", ctl_i)
            + D("control", "I", "P2") - p2["control"] - gap12,
        "RD, RWE at the registers, to P2": max(instr + w.bus("rom", "regfile", reg["RD"]),
                                             dec + w("control", "RWE", "regfile"))
            + D("regfile", "RD, RWE, INH", "registers") - p2["regfile"] - gap12,
    }

    def alu(start, controls):
        at = max(start + w.bus("regfile", "alu", b("A", B8) + b("B", B8)), controls)
        return at + D("alu", "A, B, operation", "D") + alu_d + into_w, \
            at + D("alu", "A, B, operation", "flag capture latch") - p1["alu"]

    result, flags = alu(regs, ops)
    late_result, late_flags = alu(p2["regfile"] + D("regfile", "P2", "A, B") - gap23, 0)
    normal = short | {
        "ALU result into the W latch": result,
        "ALU result into the W latch, from P2": late_result,
        "flags into the capture latch": flags,
        "flags into the capture latch, from P2": late_flags,
        "HIT off at the flag latch, to P2": dec + w("control", "PIX", "screen")
            + D("screen", "controls", "M, HIT, INH off") + w("screen", "HIT", "alu")
            + D("alu", "HIT, FE", "flag latch") - p2["alu"] - gap12,
        "old position A at the screen": max(regs, p2["regfile"] + D("regfile", "P2", "A, B") - gap23)
            + w.bus("regfile", "screen", b("A", B8)) + 4 - p1["screen"],
    }
    return {"P1-P2": p12, "P1-P2 long": p12 | p12_long, "P2-P3": p23, "P3-P1": normal, "P3-P1 short": short}


def spacing(found):
    return max(*found.values(), arch.PULSE) + SLACK


def holds(w, D=measured):
    """{name: spare rt}: the screen must keep HIT and INH while P2 writes flags and registers."""
    keep = w("clock", "P2", "screen") + D("screen", "P2", "HIT, INH hold")
    return {
        "INH for the registers": keep + w("screen", "INH", "regfile") - arch.PULSE
            - w("clock", "P2", "regfile") - D("regfile", "P2", "RD, RWE, INH hold"),
        "HIT until the flags are closed": keep + w("screen", "HIT", "alu") - arch.PULSE
            - w("clock", "P2", "alu") - D("alu", "P2", "flag latch"),
    }


def cycles(gaps):
    tail = gaps["P2-P3"]
    return {"short": gaps["P3-P1 short"] + gaps["P1-P2"] + tail,
            "normal": gaps["P3-P1"] + gaps["P1-P2"] + tail,
            "long": gaps["P3-P1"] + gaps["P1-P2 long"] + tail}


def main():
    from .computer import wires
    source = budget if "--budgets" in sys.argv else measured
    w = Wires(wires())
    found = constraints(w, source)
    for name, group in found.items():
        print(f"{name}: {spacing(group)} rt")
        for k, v in sorted(group.items(), key=lambda t: -t[1])[:4]:
            print(f"    {v:4}  {k}")
    for name, spare in holds(w, source).items():
        print(f"spare {spare:3}  {name}")
    print("cycles", cycles({k: spacing(v) for k, v in found.items()}))


if __name__ == "__main__":
    main()
