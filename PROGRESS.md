# Progress

## State on 24.12.2026

Phase 1 is done. Lukas approved the design on 25.12.2026 (Swiss time), so phase 2 can start: one thread per module.

| Item | State |
|---|---|
| MCHPRS driver (`sim/`, `rsc/sim.py`) | works, reference engine and Redpiler |
| 1-bit full adder | tested, `modules/full_adder` |
| Assembler, emulator, three acceptance programs | tested in the emulator only |
| Floor plan, ports, wiring generator | wiring simulated complete, without modules |
| 8x8 storage prototype | tested, `modules/memory_cell` |
| Decoder, RAM, ROM, clock, PC, register file | merged, each module's own tests pass |
| ALU, display | in work, one thread each |
| Integration (`rsc/computer.py`, `tests/test_integration.py`) | the six merged modules match the emulator on random programs |

Test output: `reports/phase1_tests.txt`.

## Starting a module (phase 2)

1. Read the interface rules and your module's section in ARCHITECTURE.md. `rsc/arch.py` holds the same data for code.
2. Work in `modules/<name>/` with `generate.py`, the `.schem`, and tests in `tests/test_<name>.py`.
3. Build with `rsc.blocks.Grid`. Use `run_wire` for wires, `rsc.pla.pla` for two-level logic and `modules/memory_cell` for storage.
4. Test with `rsc.sim.Bench`, in both engines, in four rotations and at several positions. Check `burnout()` stays below 8.
5. Propose interface changes in INTERFACE_CHANGES.md on your branch and message the lead thread ("Design the redstone computer"). Do not edit `rsc/arch.py`.
6. When all tests pass, message the lead thread with the branch name and the measured delays.

## Things learned

- `Grid.set` raises on collisions. Do not work around it.
- Redpiler does not publish comparator levels, so read the dust behind the comparator.
- Export with `Sim.settled_grid()`, so that pasting triggers no activity.
- MCHPRS loads unknown blocks as air without an error. `Grid` therefore has a list of allowed blocks.
- mcschematic has no enum entry for 26.3. `rsc/versions.json` supplies the data version.
