"""Module delays measured in phase 2, in rt, for the clock calculation.

Sources: modules/<name>/delays.json or README.md. Each value must stay within its budget in
rsc/arch.py. Where a module gives both a measured and a longest-path figure, this has the
larger one.
"""
from . import arch

DELAYS = {
    ("pc", "P3", "PC"): 6,
    ("pc", "T, JMP, BZ, BC, Z, C", "next-PC latch"): 10,
    ("pc", "PC", "next-PC latch"): 15,
    ("pc", "P1", "next-PC latch"): 6,
    ("rom", "A", "I"): 15,
    ("decoder", "I", "every output"): 10,
    ("ram", "A, MRE", "D"): 26,
    ("ram", "P2", "write latch"): 4,
    ("display", "P2", "value latch"): 5,
    ("regfile", "RA, RB", "A, B"): 17,
    ("regfile", "P2", "A, B"): 18,
    ("regfile", "D", "write-back latch"): 0,
    ("regfile", "P1", "write-back latch"): 6,
    ("regfile", "P2", "registers"): 11,
    ("alu", "A, B, operation", "D"): 26,
    ("alu", "A, B, operation", "flag capture latch"): 29,
    ("alu", "P1", "flag capture latch"): 4,
    ("alu", "P2", "flag latch"): 5,
    ("alu", "P2", "Z, C"): 7,
    ("clock", "HALT", "phase gate"): 2,
}


def delay(module, source, target):
    rt = DELAYS[module, source, target]
    assert rt <= arch.budget(module, source, target)
    return rt
