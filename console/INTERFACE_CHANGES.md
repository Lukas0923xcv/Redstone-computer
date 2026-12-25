# Proposed interface changes

Format: date, module, what in `console/arch.py` or `console/ARCHITECTURE.md`, why, effect on other modules. The lead thread writes the decision below each entry.

## 2026-12-25, screen: two rows of ports

`console/check.py`, `console/ARCHITECTURE.md` (module contract). Allow the screen's ports at y = 1 **and y = 3**, both on the north face, still on even x with one repeater each.

Why: the screen has 42 ports. At a pitch of 2 the north face of a box 56 wide holds 28. The south face cannot take the rest, because the lines under the lamps fill the levels right behind it from wall to wall, and the architecture keeps east and west free.

Effect on other modules: none. For the wiring generator: the wire to a port at y = 3 is the wire to a port at y = 1 moved up by two blocks. Both can climb at the same x, as staircases two levels apart, if the upper one stands on glass.
