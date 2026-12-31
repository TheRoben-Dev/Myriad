# Myriad

A local-first planning app for Mac and Linux. You describe a goal, and Myriad asks for what it needs, then
produces a plan with risks, side effects and honest likelihoods. All AI runs on your own computer.

**Status: milestone 9 of 9 (forecasts of your own numbers).** Describe a goal, check how Myriad understood it, answer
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

## If you carry on as before

Attach a table with dates and numbers, such as savings per month, a bank export or your weight. If the goal depends on
them, the plan shows where they are heading if nothing changes, and how likely that is to reach the goal.

The model only points at the columns. Code reads them, goes back to earlier points in your numbers, and tests which
method would have forecast the rest best. The size of those errors becomes the range.

| Method | When it is used |
| --- | --- |
| Four simple ones: the latest value, the average, the usual change, the same as last year or week | From the start |
| [LightGBM](https://github.com/microsoft/LightGBM), fitted on your numbers | If it was at least 5% closer than the best simple one, and closer in more than half the tests |
| [Chronos-3 mini](https://huggingface.co/amazon/chronos-3-mini), an optional download of 93 MB under Models | The same rule |

| Your numbers | What you see |
| --- | --- |
| Reach far enough back for at least three separate tests | A range and a chance in percent, marked "Your data" |
| A little shorter, or the deadline is far away | A range, and why there is no chance |
| Fewer than about ten periods, many gaps, or ranges that would have been too narrow in the tests | Why there is no forecast |

A forecast says nothing about what the plan leads to, or why the numbers are what they are, and it does not change the
verdict. "This is not about my goal" leaves it out of the next plan, and only the rows that it was about.

## Follow a plan, and let Myriad learn from it

Choose "Follow this plan", tick off the steps, and tell Myriad how it went. The page then shows what the plan
said beside what happened. When all steps are done, or the deadline has passed, Core asks by itself.

| What Myriad learns | How it is used | When |
| --- | --- | --- |
| How far off the times and costs were | New ranges move the same way, by less than your average while the goals are few | From 5 finished goals of about the same size, and only if it would have made earlier plans better |
| How many similar goals you reached | "4 of 6" beside the published figures, marked "Your data", with a range | Shown from the first, counts in the verdict from 5 |
| What surprised you, and risks that came true | Come up as questions or risks when a new goal is similar | From the first |

All of it is counted by code on your computer. The model is not retrained, and is never told how the earlier
goals went when it picks which ones are similar. Under History you see how well the plans have held, and can
switch each of the three off. Leave a single goal out with "Myriad may learn from this goal".

## Save a plan as a file

"Take the plan with you", below the plan, saves it as a PDF or as Markdown, in the language of the app. The file has
the verdict, steps, risks and where the numbers come from. It is not protected, so think of who gets it.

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

Keys are kept in the keychain of the system, never in the database, the logs or what the model reads.

### Watched values

Under a plan you can choose a value that came from a source, and a limit for it. While the app is open,
Myriad asks the source again, from every 15 minutes to once a week depending on how often it changes. When the
limit is reached, the goal is flagged and Core asks if the plan should be made again. The plan never changes
by itself. Web pages cannot be watched.

## Install the app

| System | File | How |
| --- | --- | --- |
| Mac with Apple silicon, macOS 14.5 or later | `Myriad_0.9.0_aarch64.dmg` | Open it and drag Myriad to Applications |
| Debian, Ubuntu and similar, 64-bit Intel or AMD | `Myriad_0.9.0_amd64.deb` | `sudo apt install ./Myriad_0.9.0_amd64.deb` |

Both files are under Actions, in the latest run, for 7 days, or you can build them yourself.

The Mac app is not signed with an Apple Developer account, so macOS stops a downloaded copy the first time:

1. Open Myriad, and close the message that says it could not be checked.
2. Open System Settings, Privacy & Security, scroll down, and choose Open Anyway beside Myriad.
3. Confirm with your password. After that it opens as usual.

A copy that you built on the same Mac opens at once.

On Linux the model runs on the graphics card through Vulkan, or on the processor if there is none, which is much
slower. Reading text in images only works on a Mac.

## Build it

Needs Node 24, [uv](https://docs.astral.sh/uv/), Rust and a C++ compiler, which builds LightGBM once in a minute or two. On a Mac also Xcode Command Line Tools, and on Linux
`libwebkit2gtk-4.1-dev librsvg2-dev patchelf file binutils`.

```bash
(cd app && npm ci) && ./scripts/build_mac.sh    # or build_linux.sh
```

The script downloads the pinned llama.cpp engine and checks it, runs the Python and interface tests,
packages the backend, and builds the app and its installer in `app/src-tauri/target/release/bundle`.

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

`evals.forecast` takes the same options, reads a made-up table for each of 12 goals as the app does, and checks that the model picks the right numbers to forecast. `--only 1,8` runs some of them.

Close the app first. The model also plays the user, from the descriptions in `evals/cases.json`. No
goals are saved.

## Working without a Mac

GitHub runs the tests on Linux and macOS for every change, with a stand-in for the AI model. It also
builds both installers, which are under Actions, in the latest run, for 7 days.

| Works anywhere | Needs a Mac |
| --- | --- |
| Backend and interface code, with their tests | Reading text in images |
| Prompts and rules, checked with the stand-in | Building and trying the Mac app (GitHub can build it) |
| The interface in a browser, with a running backend | Checking answers with the real model: Apple silicon and about 24 GB of memory for Gemma |

On Linux, set up and test the backend with `cd backend && uv sync && uv run pytest`, and the interface
with `cd app && npm ci && npm test`.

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
| Following a plan, and comparing it with what happened | `backend/myriad/planning/tracking.py` |
| What earlier goals say about a new one | `backend/myriad/planning/learning.py`, with its limits in `config/learning.py` |
| What an exported plan says, and how it looks | `app/src/exporting.ts`, `backend/myriad/export` |
| Finding and reading series in tables, and what a forecast says | `backend/myriad/planning/series.py` |
| Forecasting methods, their tests on the past, and Chronos | `backend/myriad/forecast`, with its limits in `config/forecast.py` |
| Published figures that ship with the app, with sources | `backend/myriad/config/base_rates.json` |
| llama.cpp engine (downloaded, not in git) | `vendor/engine` |
| Mascot sketch | `design/core-mascot.html` |
| Your data | `~/Library/Application Support/dev.roben.myriad`, on Linux `~/.local/share/dev.roben.myriad` |
| Downloaded models | `models` in the data folder, unless you choose another |
| Logs | `~/Library/Logs/dev.roben.myriad`, on Linux `logs` in the data folder |

To add a source, add a file with a `Connector` class in `backend/myriad/live/connectors`, with tests
that use saved answers. It is found by itself. Its texts go in `app/src/locales`.

To add a published figure, read it in its source first, and add who, when, a link and the date you checked
it to `base_rates.json`, in English and Swedish.

To add a statistic, look at its table at the source first, and add it to `statistics.json` in both languages.
Its choices must leave one number for each period.

Decisions and their reasons are in [DECISIONS.md](DECISIONS.md).
