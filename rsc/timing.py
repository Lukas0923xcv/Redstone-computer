"""Wire delays (measured in the simulator) and the phase spacing they allow.

Times are at the clock's output ports. A module's own port repeaters belong to its budget, so
the wire delay is the measured one minus the two port repeaters of the test fixture.
"""
import json
from pathlib import Path

from . import arch
from .interconnect import build_with_port_repeaters, plan
from .measured import delay
from .sim import Bench

RESULT = Path(__file__).resolve().parent.parent / "reports" / "wire_delays.json"
FASTEST = 2  # least delay through any module: its two port repeaters
SLACK = 2    # extra spacing so that no result depends on same-tick order


def measure(**kw):
    """{driver: {sink: rt}} for every connection, worse of rising and falling edge."""
    grid, ins, outs = build_with_port_repeaters()
    with Bench(grid, ins, outs, **kw) as bench:
        res = bench.run([{k: b} for k in ins for b in (1, 0)], per_output=True)
    out = {}
    for i, k in enumerate(ins):
        up, down = res[2 * i][1], res[2 * i + 1][1]
        out[k] = {s: max(up[s], down[s]) - 2 for s in outs if up[s] or down[s]}
    return out


def phases(wires, B=arch.budget):
    """Smallest legal spacing between the phases, with the constraint that sets each one.

    B(module, from, to) gives module delays: the budgets, or rsc.measured.delay.
    """
    def w(src, dst):
        return wires[src][dst]

    def bus(src, dst, bits):
        return max(w(f"{src}{i}", f"{dst}{j}") for i, j in bits)

    def least(src, dst, bits):
        return min(w(f"{src}{i}", f"{dst}{j}") for i, j in bits)

    def same(n):
        return [(i, i) for i in range(n)]

    W = arch.PULSE
    dec_bits = [(i, i) for i in [*range(8), *range(12, 16)]]

    # -- P3 to the next P1: everything downstream of a new PC -------------------------------
    pc = w("clock.P3", "pc.P3") + B("pc", "P3", "PC")
    instr = pc + bus("pc.PC", "rom.A", same(6)) + B("rom", "A", "I")
    dec = instr + bus("rom.I", "decoder.I", dec_bits) + B("decoder", "I", "every output")
    regs = instr + max(bus("rom.I", "regfile.RB", [(i + 3, i) for i in range(3)]),
                       bus("rom.I", "regfile.RA", [(i + 6, i) for i in range(3)])) \
        + B("regfile", "RA, RB", "A, B")

    def after_regs(regs, dec):
        """Earliest P1 for operands and controls that are stable at these times."""
        at_alu = max(regs + bus("regfile.A", "alu.A", same(8)), regs + bus("regfile.B", "alu.B", same(8)),
                     max(dec + w(f"decoder.{op}", f"alu.{op}") for op in arch.ALU_OPS))
        at_ram = max(regs + bus("regfile.A", "ram.A", same(5)), dec + w("decoder.MRE", "ram.MRE"))
        d_setup = B("regfile", "D", "write-back latch") - w("clock.P1", "regfile.P1")
        return {
            "ALU result into the write-back latch":
                at_alu + B("alu", "A, B, operation", "D") + bus("alu.D", "regfile.D", same(8)) + d_setup,
            "loaded byte into the write-back latch":
                at_ram + B("ram", "A, MRE", "D") + bus("ram.D", "regfile.D", same(8)) + d_setup,
            "flags into the capture latch":
                at_alu + B("alu", "A, B, operation", "flag capture latch") - w("clock.P1", "alu.P1"),
        }

    next_pc = B("pc", "T, JMP, BZ, BC, Z, C", "next-PC latch") - w("clock.P1", "pc.P1")
    p3_p1 = after_regs(regs, dec)
    p3_p1 |= {
        "HALT at the phase gate": dec + w("decoder.HALT", "clock.HALT") + B("clock", "HALT", "phase gate"),
        "PC + 1 into the next-PC latch": pc + B("pc", "PC", "next-PC latch") - w("clock.P1", "pc.P1"),
        "branch controls into the next-PC latch":
            dec + max(w(f"decoder.{s}", f"pc.{s}") for s in ("JMP", "BZ", "BC")) + next_pc,
    }

    # -- P1 to P2: capture latches closed before P2 changes what they look at ---------------
    p2_rf, p2_alu = w("clock.P2", "regfile.P2"), w("clock.P2", "alu.P2")
    wb_closed = W + w("clock.P1", "regfile.P1") + B("regfile", "P1", "write-back latch")
    fl_closed = W + w("clock.P1", "alu.P1") + B("alu", "P1", "flag capture latch")
    npc_closed = W + w("clock.P1", "pc.P1") + B("pc", "P1", "next-PC latch")
    p1_p2 = {
        "write-back latch closed before registers open": wb_closed - p2_rf,
        "flag capture latch closed before flags open": fl_closed - p2_alu,
        "flag capture latch closed before operands move":
            fl_closed - p2_rf - FASTEST - min(least("regfile.A", "alu.A", same(8)),
                                              least("regfile.B", "alu.B", same(8))),
        "next-PC latch closed before flags move":
            npc_closed - p2_alu - FASTEST - min(w("alu.Z", "pc.Z"), w("alu.C", "pc.C")),
    }

    # -- P2 to P3: write latches closed before the instruction moves ------------------------
    moves = w("clock.P3", "pc.P3") + FASTEST + least("pc.PC", "rom.A", same(6)) + FASTEST
    at_dec = moves + least("rom.I", "decoder.I", dec_bits) + FASTEST
    at_rf = moves + min(least("rom.I", "regfile.RD", [(i + 9, i) for i in range(3)]),
                        least("rom.I", "regfile.RA", [(i + 6, i) for i in range(3)]))
    p2_p3 = {
        "registers closed before RD moves": W + p2_rf + B("regfile", "P2", "registers") - at_rf,
        "flags closed before the operation moves": W + p2_alu + B("alu", "P2", "flag latch") - at_dec
            - min(w(f"decoder.{op}", f"alu.{op}") for op in arch.ALU_OPS),
        "RAM closed before MWE or the address moves":
            W + w("clock.P2", "ram.P2") + B("ram", "P2", "write latch")
            - min(at_dec + w("decoder.MWE", "ram.MWE"),
                  at_rf + FASTEST + least("regfile.A", "ram.A", same(5))),
        "display closed before OUTE or the value moves":
            W + w("clock.P2", "display.P2") + B("display", "P2", "value latch")
            - min(at_dec + w("decoder.OUTE", "display.OUTE"),
                  at_rf + FASTEST + least("regfile.A", "display.V", same(8))),
    }

    def pick(constraints):
        name = max(constraints, key=constraints.get)
        return max(constraints[name], W) + SLACK, name, constraints

    a, b = pick(p1_p2), pick(p2_p3)
    # New register values and flags also have to ripple through, starting from P2.
    late = after_regs(p2_rf + B("regfile", "P2", "A, B"), 0)
    late["new flags into the next-PC latch"] = p2_alu + B("alu", "P2", "Z, C") \
        + max(w("alu.Z", "pc.Z"), w("alu.C", "pc.C")) + next_pc
    p3_p1 |= {f"{k}, from P2": v - b[0] for k, v in late.items()}
    return {"P3-P1": pick(p3_p1), "P1-P2": a, "P2-P3": b}


if __name__ == "__main__":
    wires = measure()
    RESULT.parent.mkdir(exist_ok=True)
    RESULT.write_text(json.dumps(wires, indent=1, sort_keys=True) + "\n")
    for title, source in (("budgets", arch.budget), ("measured delays", delay)):
        result = phases(wires, source)
        print(f"-- with {title}")
        for k, (gap, name, constraints) in result.items():
            print(f"{k}: {gap} rt, set by: {name}")
            for n, v in sorted(constraints.items(), key=lambda t: -t[1]):
                print(f"    {v:4}  {n}")
        total = sum(v[0] for v in result.values())
        print(f"cycle {total} rt = {total / 10:.1f} s per instruction at 20 TPS")
