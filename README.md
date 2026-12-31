# Myriad

A local-first planning app for Mac. You describe a goal, and Myriad asks for what it needs, then
produces a plan with risks, side effects and honest likelihoods. All AI runs on your own computer.

**Status: milestone 7 of 9 (more sources and watched values).** Describe a goal, check how Myriad understood it, answer
a few questions, and get a verdict and up to three different plans side by side, with one recommended.
If the goal is to choose, such as keeping or selling something, you get the options side by side and a
recommendation. Change an answer to get a new version.

Attach files to a goal, and Myriad looks there before it asks you:

| Kind | Formats |
| --- | --- |
| Tables | CSV, TSV, XLSX, JSON, Parquet |
| Documents | PDF, DOCX, TXT, Markdown |
| Images | PNG, JPG (only the text in them, read by macOS) |

Each fact from a file shows its source, and you confirm the uncertain ones. When sources differ, Myriad picks
one and shows why, and you can change it. What you have said yourself always counts most.

The AI runs on this computer, and your goals and files are stored on it.

## Likelihoods

The model never writes a number of its own. It picks sizes, such as "weeks" or "medium", and code plays
each plan through 10,000 times to get a time, a cost and a chance to keep to your limits.

| It rests on | Shown as |
| --- | --- |
| Your own exact numbers | A percentage |
| Published figures about others | A percentage, with who was counted, when and by whom |
| The model's judgement | Low, medium or high, never a percentage |

A result is as weak as the weakest thing that affects it. "What to find out first" shows which unknowns
move the plan most. Published figures come from pages and files, and from a short list that ships with
the app and works offline. If none fits, Myriad says so.

## Live data

Myriad can look up exchange rates, weather and official statistics, search the web and read web pages
before it makes a plan. Each
fact shows where it came from, the sentence it was found in, and its date. Under Settings you choose:

| Look things up | What happens |
| --- | --- |
| Ask me each time (from the start) | Core shows exactly what would be sent, and you approve or remove each item |
| Automatically | Myriad looks things up by itself, and shows what was sent |
| Never | Nothing is looked up. Only a model you choose to download uses the internet |

| Source | Setup | What is sent |
| --- | --- | --- |
| Exchange rates from the European Central Bank | None | Nothing about you |
| Weather from [Open-Meteo](https://open-meteo.com), when the goal is outdoors and has a date | None | The place you named, and then where it is on the map |
| Statistics from Eurostat, or the World Bank outside Europe | None | Which figure, and for which country |
| Your own address that answers with JSON | Under Settings, where you pick the value from its answer | The address, and your key if it needs one |
| Web pages you link to in a goal | None | The address of the page |
| Web search with Brave Search | A key from [brave.com/search/api](https://brave.com/search/api/) | The search words and the key |
| Web search with your own [SearXNG](https://docs.searxng.org) | Its address | The search words |

Without a search service, everything else still works. SearXNG must allow JSON: add
`json` under `search: formats:` in its `settings.yml`. A SearXNG on your own computer or network works
after you allow that one address in Settings.

Keys are kept in the macOS keychain, never in the database, the logs or what the model reads.

### Watched values

Under a plan you can choose a value that came from a source, and a limit for it. While the app is open,
Myriad asks the source again, from every 15 minutes to once a week depending on how often it changes. When the
limit is reached, the goal is flagged and Core asks if the plan should be made again. The plan never changes
by itself. Web pages cannot be watched.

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
| Verdicts on 19 goals, with a real model (about 15 minutes before milestone 6, longer with several plans) | see below |

```bash
cd backend && uv run python -m evals.run --data-dir "$HOME/Library/Application Support/dev.roben.myriad" --model gemma-4-26b
```

Close the app first. The model also plays the user, from the descriptions in `evals/cases.json`. No
goals are saved.

## Working without a Mac

GitHub runs the tests on Linux and macOS for every change, with a stand-in for the AI model. It also
builds the Mac app, which is under Actions, in the latest run, for 7 days. It is not signed by a known
developer, so macOS asks for approval the first time.

| Works anywhere | Needs a Mac |
| --- | --- |
| Backend and interface code, with their tests | Reading text in images |
| Prompts and rules, checked with the stand-in | Building and trying the app itself (GitHub can build it) |
| The interface in a browser, with a running backend | Checking answers with the real model: Apple silicon and about 24 GB of memory for Gemma |

On Linux, set up and test the backend with `cd backend && uv sync && uv run pytest`, and the interface
with `cd app && npm ci && npm test`. The app itself is not made for Linux yet.

Never commit your own goals, files or the database. The examples in the tests are made up.

## Where things are

| What | Where |
| --- | --- |
| Interface | `app/src` |
| App shell, starts and stops the backend | `app/src-tauri/src` |
| Backend | `backend/myriad` |
| Model list, with sources and checksums | `backend/myriad/config/models.json` |
| Reading files, and the guard around model-written SQL | `backend/myriad/files` |
| Limits for files | `backend/myriad/config/files.py` |
| Sources for live data, one file each | `backend/myriad/live/connectors` |
| The only code that fetches live data, and its address checks | `backend/myriad/live/net.py` |
| What may not be in a search | `backend/myriad/planning/privacy.py` |
| Statistics, with the words that bring them up, their names and tables | `backend/myriad/config/statistics.json` |
| Which weather, statistics and own sources are offered, and what they mean | `backend/myriad/planning/sources.py` |
| Watched values | `backend/myriad/planning/watching.py` |
| Limits for live data | `backend/myriad/config/live.py` |
| Colours, shapes and timings for movement | `app/src/styles.css`, `app/src/motion.ts` |
| Limits for memory and loading | `backend/myriad/config/memory.py` |
| Prompts, one for each step | `backend/myriad/planning/prompts.py` |
| Rules for the verdict | `backend/myriad/planning/verdict.py` |
| Ranges for time and cost, likelihoods, and settings for the simulation | `backend/myriad/config/estimates.py` |
| The simulation | `backend/myriad/planning/simulate.py` |
| Rules for which plan is recommended | `backend/myriad/planning/pick.py` |
| Published figures that ship with the app, with sources | `backend/myriad/config/base_rates.json` |
| llama.cpp engine (downloaded, not in git) | `vendor/engine` |
| Mascot sketch | `design/core-mascot.html` |
| Your data | `~/Library/Application Support/dev.roben.myriad` |
| Downloaded models | `models` in the data folder, unless you choose another |
| Logs | `~/Library/Logs/dev.roben.myriad` |

To add a source, add a file with a `Connector` class in `backend/myriad/live/connectors`, with tests
that use saved answers. It is found by itself. Its texts go in `app/src/locales`.

To add a published figure, read it in its source first, and add who, when, a link and the date you checked
it to `base_rates.json`, in English and Swedish.

To add a statistic, look at its table at the source first, and add it to `statistics.json` in both languages.
Its choices must leave one number for each period.

Decisions and their reasons are in [DECISIONS.md](DECISIONS.md).
