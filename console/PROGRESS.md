# Game computer: progress

Lead thread: "Add a game display and Pong", branch `claude/project-thread-u08pre`.

| Item | State |
|---|---|
| Instruction set, assembler, emulator, Pong | done, Pong plays in the emulator (`tests/test_console_isa.py`) |
| Interfaces (`arch.py`, `ARCHITECTURE.md`) | done |
| Modules clock, pc, rom, control, regfile, alu, screen | one thread each |
| Wiring generator, panel, integration, delivery | lead |

Module threads: branch from `claude/project-thread-u08pre`, change only `console/modules/<name>/` and `tests/test_console_<name>.py`, push to your own branch, tell the lead thread the branch, size and delays.
