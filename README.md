# Myriad

A local-first planning app for Mac. You describe a goal, and Myriad asks for what it needs, then
produces a plan with risks, side effects and honest likelihoods. All AI runs on your own computer.

**Status: milestone 3 of 9 (first real plan).** Describe a goal, check how Myriad understood it, answer
a few questions, and get a verdict and one plan with steps, risks and assumptions. Change an answer
to get a new version. Everything runs on this computer. The app only uses the internet to download a
model, and only when you ask it to.

Times, costs and likelihoods are still estimates by the model, and are marked as such. Files, live
data and published statistics come in later milestones.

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
| Verdicts on 13 goals, with a real model (about 10 minutes) | see below |

```bash
cd backend && uv run python -m evals.run --data-dir "$HOME/Library/Application Support/dev.roben.myriad" --model gemma-4-26b
```

Close the app first. The model also plays the user, from the descriptions in `evals/cases.json`. No
goals are saved.

## Where things are

| What | Where |
| --- | --- |
| Interface | `app/src` |
| App shell, starts and stops the backend | `app/src-tauri/src` |
| Backend | `backend/myriad` |
| Model list, with sources and checksums | `backend/myriad/config/models.json` |
| Limits for memory and loading | `backend/myriad/config/memory.py` |
| Prompts, one for each step | `backend/myriad/planning/prompts.py` |
| Rules for the verdict | `backend/myriad/planning/verdict.py` |
| Ranges for time and cost | `backend/myriad/config/estimates.py` |
| llama.cpp engine (downloaded, not in git) | `vendor/engine` |
| Mascot sketch | `design/core-mascot.html` |
| Your data | `~/Library/Application Support/dev.roben.myriad` |
| Downloaded models | `models` in the data folder, unless you choose another |
| Logs | `~/Library/Logs/dev.roben.myriad` |

Decisions and their reasons are in [DECISIONS.md](DECISIONS.md).
