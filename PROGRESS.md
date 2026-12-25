# Progress

## State on 25.12.2026

All three phases are done in the simulator. `computer.schem` holds Fibonacci and passes the three acceptance programs. What is left is Lukas's check in vanilla 26.3, listed in `reports/test_report.md`.

| Item | State |
|---|---|
| MCHPRS driver (`sim/`, `rsc/sim.py`) | works, reference engine and Redpiler |
| Eight modules in `modules/` | merged, each module's own tests pass, no interface changes were needed |
| Clock spacing | 20/24/106 rt from measured delays (`rsc/measured.py`), 15.0 s per instruction |
| `rsc/computer.py` | joins the modules, writes `computer.schem` or a ROM, runs in step with the emulator |
| `tests/test_computer.py` | acceptance tests on the delivered file |

If something fails in vanilla: find the first wrong signal, reproduce the rule as a test in `tests/test_simulator.py`, fix the generator of that module, rebuild its `.schem` and `computer.schem` (`python -m rsc.computer programs/fibonacci.asm -o computer.schem`), run all tests again. Never edit a schematic by hand.

## Changing a module

1. Read the interface rules and your module's section in ARCHITECTURE.md. `rsc/arch.py` holds the same data for code.
2. Work in `modules/<name>/` with `generate.py`, the `.schem`, and tests in `tests/test_<name>.py`.
3. Build with `rsc.blocks.Grid`. Use `run_wire` for wires, `rsc.pla.pla` for two-level logic and `modules/memory_cell` for storage.
4. Test with `rsc.sim.Bench`, in both engines, in four rotations and at several positions. Check `burnout()` stays below 8.
5. Propose interface changes in INTERFACE_CHANGES.md first. Do not edit `rsc/arch.py` alone.
6. Put new delays into `rsc/measured.py`, check the spacing with `python -m rsc.timing`, rebuild `computer.schem`.

## Things learned

- `Grid.set` raises on collisions. Do not work around it.
- Redpiler does not publish comparator levels, so read the dust behind the comparator.
- Export with `Sim.settled_grid()`, so that pasting triggers no activity.
- MCHPRS loads unknown blocks as air without an error. `Grid` therefore has a list of allowed blocks.
- mcschematic has no enum entry for 26.3. `rsc/versions.json` supplies the data version.
