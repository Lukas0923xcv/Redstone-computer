# Proposed interface changes

Format: date, module, what in `console/arch.py` or `console/ARCHITECTURE.md`, why, effect on other modules. The lead thread writes the decision below each entry.

## 2026-12-25, screen: two rows of ports

`console/check.py`, `console/ARCHITECTURE.md` (module contract). Allow the screen's ports at y = 1 **and y = 3**, both on the north face, still on even x with one repeater each.

Why: the screen has 42 ports. At a pitch of 2 the north face of a box 56 wide holds 28. The south face cannot take the rest, because the lines under the lamps fill the levels right behind it from wall to wall, and the architecture keeps east and west free.

Effect on other modules: none. For the wiring generator: the wire to a port at y = 3 is the wire to a port at y = 1 moved up by two blocks. Both can climb at the same x, as staircases two levels apart, if the upper one stands on glass.

Decision of the lead (2026-12-25): no second row, since an output there cannot run down over glass. Ports may use the east and west faces instead, y = 1, even z. `check.py` accepts it.
## Decided on 25.12.2026

- regfile: P1 to W may take 6 rt, it was 4. Accepted.
- rom: box limit 52 x 36 x 48 instead of 72 x 32 x 48. Accepted.
- screen: a second port row at y = 3, because 42 ports do not fit the north face. Declined: a signal cannot run down from the upper row over the glass the lower row needs. Ports may use the east and west faces instead.
2026-12-25, rom: in `console/arch.py`, change the ROM's size from (72, 32, 48) to (52, 36, 48). Why: eight layers of 16 words are 35 blocks high, but the module gets 22 columns narrower. Effect on other modules: none, the ports stay at y = 1.

Decision (lead, 2026-12-25): accepted.
- LD and ST: the ALU adds rb to every address, and for ST rb is the data. Found when the joined computer ran its first ST (5 + 12 = 17 was written instead of 5). The address is now ra >> 1, through SHR. Changes control, the emulator and Pong.
