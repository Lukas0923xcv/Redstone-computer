"""What the ALU consists of, without positions: parts and the nets that join them.

Part: (kind, input, side input, outputs, extras). A net of a bit slice may carry an offset:
"N:1" is the carry net of the next higher bit. "net@4" asks the search for at most 4 dust
between source and part, on whichever of the two it stands, where a signal has to arrive strong.
Comparators hand a weak signal on as it is, so what follows them must be near. Extras: amp = the side input
comes through a repeater that points into the part, which is a latch if the part is a repeater.

One bit, with the operation coded in four rows that all bits share:

    r = b AND K1  OR  NOT b AND K2          K1 = AND, OR, SUB
    e = a  OR  b AND K2  OR  NOT b AND K3   K2 = ADD, OR, XOR
    d = a AND NOT r                         K3 = SUB
                                            AR = ADD, SUB
                                            EN = any of the five
    e AND NOT d is the result without a carry, d makes a carry, NOT e stops one.
    N(i+1) = N(i) AND NOT d  OR  NOT e  OR  NOT AR       N = NOT carry, N(0) = NOT SUB
    s = N XOR nu,  nu = d OR NOT e       D = s AND EN  OR  SHR AND a of the next bit

The gate EN sits right at the output: D is shared with another module, so it has to go to 0
soon after the operation ends and must not flicker while A and B change without an operation.
"""
from collections import namedtuple

Part = namedtuple("Part", "kind input side outputs amp delay", defaults=(None, (), False, 1))
ROWS = ("K1", "K2", "K3", "AR", "SHR", "EN", "NZ", "SH0")   # along x through all bits
PITCH = 6

SLICE = {
    "A": Part("in", None, None, ("a",)),
    "B": Part("in", None, None, ("b",)),
    "D": Part("out", "o"),
    "Tnb": Part("torch", "b", None, ("nb",)),
    "C1": Part("comparator", "K1", "nb", ("r@5",)),          # rear AND NOT side
    "C2": Part("comparator", "K2", "b", ("r@5",)),
    "C3": Part("comparator", "K2", "nb", ("q@3",)),
    "C4": Part("comparator", "K3", "b", ("q@3",)),
    "Rq": Part("repeater", "q", None, ("e",)),
    "Ra": Part("repeater", "a", None, ("e",)),
    "Cd": Part("comparator", "a", "r", ("d",), True),
    "Tk": Part("torch", "e", None, ("N:1", "nu")),
    "Rd": Part("repeater", "d", None, ("nu",)),
    "Cc": Part("comparator", "N@7", "d", ("N:1",), True),
    "Tar": Part("torch", "AR", None, ("N:1",)),
    "Rn": Part("repeater", "N", None, ("n",)),
    "X1": Part("comparator", "n@4", "nu@4", ("s@4",)),     # a rest of up to 4 left by unequal
    "X2": Part("comparator", "nu@4", "n@4", ("s@4",)),     # levels dies on the way to D
    "Tne": Part("torch", "e", None, ("ne",)),              # e = a during SHR
    "Toff": Part("torch", "EN", None, ("off",)),
    "Gate": Part("comparator", "s", "off@0", ("o@5",)),
    "SH": Part("comparator", "SHR", "ne", ("o:-1@5",)),
    "Rz": Part("repeater", "o", None, ("NZ",)),            # NZ = any result bit
}

# West of bit 0: from the operation ports to the rows.
WEST = {
    **{op: Part("in", None, None, (net,)) for op, net in
       (("ADD", "add"), ("OR", "or"), ("SUB", "K3"), ("XOR", "xor"), ("AND", "and"), ("SHR", "SHR"))},
    "add_K2": Part("repeater", "add", None, ("K2",)),
    "add_AR": Part("repeater", "add", None, ("AR",)),
    "or_K1": Part("repeater", "or", None, ("K1",)),
    "or_K2": Part("repeater", "or", None, ("K2",)),
    "xor_K2": Part("repeater", "xor", None, ("K2",)),
    "and_K1": Part("repeater", "and", None, ("K1",)),
    "sub_K1": Part("repeater", "K3", None, ("K1",)),
    "sub_AR": Part("repeater", "K3", None, ("AR",)),
    "K1_EN": Part("repeater", "K1", None, ("EN",)),
    "K2_EN": Part("repeater", "K2", None, ("EN",)),
    "carry_in": Part("torch", "K3", None, ("N.0",)),
}

# East of bit 7: flags. SH0 is a0 AND SHR from bit 0; the carry joins it, so it is the new C.
EAST = {
    **{p: Part("in", None, None, (net,)) for p, net in
       (("CE", "ce"), ("FE", "fe"), ("HIT", "fc"), ("P1", "p1"), ("P2", "p2"), ("RST", "rst"))},
    "Z": Part("out", "qz"),
    "C": Part("out", "qc"),
    "sub_ce": Part("repeater", "K3", None, ("ce",)),
    "no_ce": Part("torch", "ce", None, ("N.8",)),
    "carry": Part("torch", "N.8", None, ("SH0",)),
    "zero": Part("torch", "NZ", None, ("zr",)),
    "shut1": Part("torch", "p1", None, ("l1",)),
    "captureC": Part("repeater", "SH0", "l1", ("fc",), True),
    "captureZ": Part("repeater", "zr", "l1", ("fz",), True),
    "nfe": Part("torch", "fe", None, ("nfe",)),
    "gate": Part("comparator", "p2@3", "nfe@1", ("g",)),
    "rst_g": Part("repeater", "rst", None, ("g",)),
    "shut2": Part("torch", "g", None, ("l2",)),
    # On release of RST the latch must close before its input returns, hence the 4 rt.
    "clearC": Part("comparator", "fc", "rst", ("hc",), True, 4),
    "clearZ": Part("comparator", "fz", "rst", ("hz",), True, 4),
    "latchC": Part("repeater", "hc", "l2", ("qc",), True),
    "latchZ": Part("repeater", "hz", "l2", ("qz",), True),
}
