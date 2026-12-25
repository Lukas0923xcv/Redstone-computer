# Proposed interface changes

Format: date, module, what in `console/arch.py` or `console/ARCHITECTURE.md`, why, effect on other modules. The lead thread writes the decision below each entry.

## Decided on 25.12.2026

- regfile: P1 to W may take 6 rt, it was 4. Accepted.
- rom: box limit 52 x 36 x 48 instead of 72 x 32 x 48. Accepted.
- screen: a second port row at y = 3, because 42 ports do not fit the north face. Declined: a signal cannot run down from the upper row over the glass the lower row needs. Ports may use the east and west faces instead.
