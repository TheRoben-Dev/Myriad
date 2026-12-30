# Decisions

Newest last. Decisions 1 to 7 were approved with the implementation plan on 2026-12-30.

1. **App id `dev.roben.myriad`.** macOS ties the data folder and saved keys to it, so changing it
   means migrating both.
2. **The Python backend owns all state.** The Tauri shell only starts and stops it. The interface
   calls it over HTTP on 127.0.0.1, on a random port, with a token made for each launch.
3. **Every value will carry its origin** (source, date, confidence, inputs), from milestone 3.
4. **Plans will be versioned, never overwritten,** so predictions can be compared with outcomes.
5. **Official llama.cpp builds, pinned by version and checksum,** behind an `InferenceBackend`.
6. **The backend ships as a PyInstaller folder,** not a single file, which would unpack itself at
   every launch.
7. **On Mac, low memory shrinks the context first,** then suggests a smaller model. This differs from
   the spec: CPU and GPU share memory, so moving layers off the GPU frees little. Linux keeps the
   spec's order.
8. **The token goes over stdin.** Arguments and environment variables can be read by other programs.
   The same pipe tells the backend when the app is gone: it closes even if the app is force-quit.
9. **Leftover processes are matched by id and start time.** macOS reuses process ids, so an id alone
   could stop an unrelated program.
10. **Migrations only go forward.** Each runs in one transaction, after a backup. A database from a
    newer version is refused and left unchanged.
11. **Mac first, Linux later.** Hardware detection on Linux reports the GPU as unknown for now.
12. **Learning from outcomes** (approved 2026-12-30). Predictions are stored from milestone 3.
    Milestone 8 adds personal corrections, own base rates and lessons. It is statistics on recorded
    outcomes, not model training, and each adjustment can be explained and switched off.
13. **Mascot: Core** (chosen 2026-12-30). A cube of cells with one missing cell as its eye. Its layers
    turn like a Rubik's Cube while it thinks. It only moves during real work, the step is also shown
    as text, and it stays still when reduced motion is on. Built in milestone 3.
