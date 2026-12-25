# Proposed interface changes

Format: date, module, what in `console/arch.py` or `console/ARCHITECTURE.md`, why, effect on other modules. The lead thread writes the decision below each entry.

2026-12-25, rom: in `console/arch.py`, change the ROM's size from (72, 32, 48) to (52, 36, 48). Why: eight layers of 16 words are 35 blocks high, but the module gets 22 columns narrower. Effect on other modules: none, the ports stay at y = 1.

Decision (lead, 2026-12-25): accepted.
