# Game computer: progress

Finished in the simulator on 25.12.2026, branch `claude/project-thread-u08pre`. Lead thread: "Add a game display and Pong". Open: Lukas's check in vanilla 26.3, list in `reports/game_report.md`.

| Item | State |
|---|---|
| Instruction set, assembler, emulator, Pong, Breakout | done |
| Modules clock, pc, rom, control, regfile, alu, screen | done, each with README, delays and tests |
| Wiring, floor plan, timing, panel, integration | done, 138 x 56 x 170 blocks |

To change a module: fix its generator, run it and its tests, `floorplan.write_ports()`, then `python -m console.timing`. If the spacing differs from `SPACING` in the clock's generator, set it there and generate the clock again. If a box or port moved, search a new floor plan with `python -m console.floorplan` first (some minutes). Then export the `.schem` files in the root and `console/roms/` with `python -m console.computer` and run `tests/test_console_computer.py`.
