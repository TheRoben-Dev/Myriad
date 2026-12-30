# Myriad

A local-first planning app for Mac. You describe a goal, and Myriad asks for what it needs, then
produces a plan with risks, side effects and honest likelihoods. All AI runs on your own computer.

**Status: milestone 2 of 9 (model manager).** You can save goals, and download, import, load, test
and delete AI models that run on this computer. There is no planning yet. The app only uses the
internet to download a model, and only when you ask it to.

## Open the app

Open `app/src-tauri/target/release/bundle/macos/Myriad.app` in Finder. You can drag it to
Applications. It runs on this Mac without an Apple Developer account. On another Mac, macOS asks
for approval in Privacy & Security first.

## Build it

Needs Xcode Command Line Tools, Node 24, [uv](https://docs.astral.sh/uv/) and Rust.

```bash
(cd app && npm ci) && ./scripts/build_mac.sh
```

The script downloads the pinned llama.cpp engine and checks it, runs the Python and interface tests,
packages the backend, and builds the app.

## Develop

```bash
scripts/fetch_engine.sh && cd app && npx tauri dev
```

The backend runs straight from `backend/myriad` in this mode. It uses the same data folder as the
installed app, so close that first.

| Tests | Command |
| --- | --- |
| Backend | `cd backend && uv run pytest` |
| Interface | `cd app && npm test` |
| App shell | `cd app/src-tauri && cargo test` |

## Where things are

| What | Where |
| --- | --- |
| Interface | `app/src` |
| App shell, starts and stops the backend | `app/src-tauri/src` |
| Backend | `backend/myriad` |
| Model list, with sources and checksums | `backend/myriad/config/models.json` |
| Limits for memory and loading | `backend/myriad/config/memory.py` |
| llama.cpp engine (downloaded, not in git) | `vendor/engine` |
| Mascot sketch | `design/core-mascot.html` |
| Your data | `~/Library/Application Support/dev.roben.myriad` |
| Downloaded models | `models` in the data folder, unless you choose another |
| Logs | `~/Library/Logs/dev.roben.myriad` |

Decisions and their reasons are in [DECISIONS.md](DECISIONS.md).
