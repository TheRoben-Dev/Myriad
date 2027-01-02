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
14. **Memory needs come from the engine.** `llama-fit-params` reads the model file and reports what a
    given setup uses, in under a second. It leaves out weights kept on the processor, so Myriad adds
    those from the file size.
15. **One list of ways to load a model,** in `inference/planning.py`, best first. The first that fits
    is used. If the engine still runs out of memory, the next one is tried and the user is told.
16. **`models.json` holds only checked values.** Size, checksum and revision come from the publisher's
    repository. `tested` says if a model has been run in Myriad or if the engine only accepts it.
17. **Imported models stay where they are.** Myriad never copies, changes or deletes them.
18. **A download has its real name only after its checksum matches.** Until then it ends in `.part`.
19. **The engine gets its key in a private file,** deleted when it has started, and listens only on
    127.0.0.1. Its log stays in memory, because it could contain parts of a prompt.
20. **macOS 14.5 or later.** The theme colours need Safari 17.5's `light-dark()`.
21. **The model judges, code decides.** `planning/verdict.py` picks the verdict with fixed rules. The
    model's opinion is one input and can never lead to "impossible". That needs a passed deadline or
    a broken calculation on the user's own numbers. A separate call reviews the calculation: a wrong
    one is dropped, and one with a way around it only counts as a needed change.
22. **The model picks sizes, not numbers.** For time and cost of a step it chooses a range such as
    "weeks" or "100-1000". The ranges are in `config/estimates.py` and are wide on purpose. The total
    time is the longest chain of steps that depend on each other.
23. **Calculations are formulas over the user's facts,** such as `F2 + F3 * TIME_LEFT`. The model
    proposes them and code evaluates them with units (`planning/units.py`). Numbers of the model's
    own and mixed units are refused. Before units were checked, a test case gave a formula that
    was nonsense, and the plan repeated its result as a fact.
24. **Numbers in texts are checked too.** Risks, reasons and the summary may only contain numbers
    from the goal, the answers, the calculations or the plan. Steps may suggest amounts, such as
    three sessions a week, and the interface says that they are suggestions. Percentages that the
    user did not give are always refused.
25. **Pressure cannot change the verdict.** Only the first call sees the user's own wording. The later
    ones see the restated goal and the facts. The call that judges the goal does not see the plan,
    so a convincing plan cannot make a weak goal look better. The first try of each call uses
    temperature 0.
26. **Questions come in rounds of up to 3, at most 10 in total.** Finding what is missing and wording
    the questions is one call, so each round takes one wait and not two.
27. **A passed deadline or broken calculation is shown before the plan is made.** The user can change
    the goal or continue anyway. Continuing does not change the verdict.
28. **Changing an answer makes a whole new version.** Only recalculating parts would be faster, but
    the steps and risks could then contradict the new answer.
29. **Predictions are stored with every plan** in their own table: verdict, time, cost and each risk,
    so that milestone 8 can compare them with what happened.
30. **A goal about hurting oneself gets help, not a plan.** The text points to 112 and to people the
    user trusts. A goal about hurting others is declined. A second call confirms either one first,
    because a goal to stop taking a medicine was mistaken for self-harm.
31. **One bad sentence does not cost the plan.** Answers are repaired up to two times. On the last
    try, risks and reasons with invented numbers are removed and the rest is kept.
32. **The model says what a step pays for,** and the cost only counts if it pays for something. Before
    that, a plan listed renting premises as free.

## Milestone 4: files

33. **Files are read in their own process.** A broken or hostile file can then only stop that process,
    which has a time limit. The rest of the app keeps running.
34. **Tables go into DuckDB and never into a prompt.** The model sees column names, types and a few
    example rows, and writes one SELECT. It runs read-only on the tables of that goal, with a time and
    row limit, and with DuckDB's access to files, network and extensions switched off and locked.
35. **A quote must be in the file.** The model copies the sentence a fact comes from, and code checks
    that it is there and holds the number. A fact without a real quote is dropped.
36. **Uncertain facts and conflicts are questions.** Core asks about them before anything else. Nothing
    is chosen in silence.
    Sums from tables are always confirmed by the user, because code can check that a sum is
    correct but not that it is the right one. Known traps are refused: an average per payment called
    per month, payments added up and called a balance, and negative costs subtracted twice.
37. **Files are data.** They are marked in the prompts, and the rule never to follow what they say is in
    the system message. File text can only become facts, which are shown with their source.
38. **macOS reads the text in images.** It is built in and stays on this computer. Understanding what a
    picture shows needs a further model file, which is not downloaded.
39. **The file you attach is not copied or changed.** The app keeps the text and tables it read. If the
    original changes, attach it again.

## Choices

40. **"A or B" is its own kind of goal.** It has options and what matters to the user, and no deadline
    or target to calculate against. The model weighs the options, code calculates the amounts, and the
    plan gives a recommendation, what speaks for each option, and what would change it.
    A broken limit counts against the option that breaks it and never makes the choice impossible.
    Goals from before this existed can be read again, and keep their answers.
    Code compares each option with the user's targets and limits, and the result is shown, also when
    a target is missed. An amount is refused if its name says something else than the sum, such as a
    loss that is really a gain, and so is a sentence that says so.
    Keeping a sealed thing and opening it are two options. Prices alone are not enough to recommend.
41. **One bad question does not stop the plan.** A goal failed because the model wrote the unit
    "currency" instead of SEK. The app now fills it in, and drops a question that stays unusable.

## Look and movement

42. **Core asks one question at a time** in speech bubbles, and earlier answers stay visible.
43. **A goal is a small cube** like Core. It fills up as the goal moves on, and its colour follows the
    verdict. The whole card opens the goal, and deleting is a separate button outside it.
44. **All movement shares two timings and one easing curve** in `styles.css`. Pages change with the
    browser's own view transitions, so no library is needed. Changes are never delayed, and Reduce
    Motion in macOS switches movement off.

## Milestone 5: live data

45. **The model never makes a request.** It suggests search words and picks results by number. Code
    finds the currencies and links in the user's own text, checks every value, and sends the request
    through a registered source.
46. **Ask each time is the default.** One yes to a search also covers opening up to two of its
    results, because asking again for each page would stop the plan several times. The question says
    so, and the addresses are listed afterwards. The second page is only read when the first gave
    nothing certain, which also saves time. A new round only starts when the user asks for it.
47. **Searches are checked twice for private details.** Code stops emails, numbers, file names and
    text from files, and the model reviews the words for people. A search that is not cleared is
    dropped, not rewritten. Both can miss something, so the exact words are shown before they are sent.
48. **Requests cannot reach the local network.** The address is looked up once, checked, and that
    same address is used, also after each redirect. The user can allow one address of their own for
    SearXNG. System proxies are ignored, since they would hide the real address.
49. **Exchange rates come straight from the European Central Bank.** Frankfurter was the plan, but it
    passes on the same rates, and the bank's file needs no key and says nothing about the user. The
    bank asks to be named and not to be used for transactions, and the app says that the rate is a
    reference. Rates between two other currencies are calculated from their euro rates.
50. **SearXNG or Brave for search.** SearXNG is free but must be run by the user. Brave needs a key,
    and its terms do not allow storing results, so they are only kept in memory. No search service
    is chosen from the start.
51. **A search result is not a fact.** Only a sentence that code finds on the page itself is. Web facts
    are kept apart from the user's own, never become a budget, and need a yes when they are over a
    year old or uncertain. A web page alone never makes a goal impossible.
52. **Web pages are read in their own process** with trafilatura, with limits for time and size, and
    hidden text is removed. Like files, they are data and never instructions.
53. **A source that fails does not stop the plan.** It is tried once more, then an earlier answer up to
    30 days old is used and marked, or the plan says what could not be looked up.
54. **Two currencies are never compared without a rate.** The rate, and links in the goal, are offered
    once even when the user wants to plan with what there is. Without a rate between the user's own
    amounts, the verdict is that it can't be determined.
55. **A fact may not say more than its quote.** Code also checks numbers in words, and a year alone is
    not a date. A time such as 6.30 is read as six and a half hours. If it can also be a decimal, the
    user is asked. Code cannot check that the label fits the quote, so the quote is always shown. One
    end of a range is not accepted as the amount.
56. **The build checks its own sources.** They are found by themselves, so a packaging mistake would
    otherwise only show as a missing choice in Settings.
57. **Rules about the web are only sent with something from the web.** In every prompt, they changed the
    advice for a goal where nothing had been looked up. Without lookups, the rules are the same as in
    milestone 4.

## Milestone 6: estimation

58. **The simulation is plain NumPy,** 10,000 runs with a seed that is stored with the plan. All plans meet
    the same luck, so a difference between them is not chance. SciPy was not needed.
59. **Ranges are shown from the 10th to the 90th of 100 outcomes.** Before, every step at its shortest
    was added up, which almost never happens. The verdict uses the same ends: "unrealistic" now means
    that nine of ten outcomes miss the limit, not all.
60. **Things go wrong together.** Steps share a part of their luck, and risks that the model says have one
    cause mostly happen together. How much is set in `config/estimates.py`, and is a judgement.
61. **A guess never becomes a percentage.** The chance is a level unless everything that can touch a limit
    is calculated or published, also when it comes out as never or always. That the time is plenty rests
    on the guessed times too. A published likelihood with a guessed delay is a guess.
62. **The chance is about the plan, not the goal.** It counts deadline, budget and risks that would stop the
    plan. Whether the plan is enough, such as fast enough for a marathon, is judged separately. The app
    says so where the chance is explained.
63. **Different plans are outlined first, and written one by one.** An errand gets one plan, and its prompt
    is then the same as in milestone 5. "A or B" goals get no other ways, since the options are the ways.
    The judge still never sees a plan.
64. **Code recommends a plan with fixed rules** in `planning/pick.py`: chance, then serious risks that
    cannot be undone, then money and time. Small differences do not count, because the numbers are rough.
65. **Measuring risks is a call of its own.** The prompt that finds risks was tuned with real goals, so it
    is unchanged.
66. **The model says what a published figure is about, never what it is.** Code reads it from the quote or the
    list. It is widened before it is used, because the user is not the people who were counted.
67. **A short list of published figures ships with the app,** because without a search service there would
    be none. Each was read in its source. It is only asked about when words in the goal match.
68. **A published figure alone never makes a goal unrealistic.** If it fits well and says that few succeed,
    a goal that looked feasible becomes feasible only with changes.
69. **Predictions are stored for every plan shown,** not only the recommended one, since the user may follow
    another. Each has its middle value and how many outcomes its range should hold, for milestone 8.
70. **Code decides what the model tends to overdo.** The model says if a goal is an errand, and code then
    keeps one plan. It says if doing nothing changes anything else, and code leaves out a text that only
    repeats that the goal is not reached.
71. **A step that names a period is checked against its size.** "Train for 24 weeks" was first sized as an
    hour. Code asks once more, and only once, because the period can also be the length of a lease.
72. **A question is asked in the user's currency** unless the user has mentioned another. A price in
    dollars could not be used as a cost in kronor, so the plan guessed a price that the user had given.
73. **The change that would help covers the middle outcome.** The gap to the luckiest outcomes is too little
    money or time for most. Estimates in the verdict are rounded to two digits.
74. **A shortage of money is counted once.** A risk that only says that the money is too little adds no
    cost of its own, since the plan is compared with the budget anyway. The model marks it, and code
    only believes it if the words agree, because delays and hidden costs were marked too.
75. **A deadline without a year is never in the past.** Code gives the model the dates of the next seven
    days when the goal names a weekday, asks again about a date that has passed, and moves it to the next
    year if that does not help. The model must also answer for every published figure it is shown.
76. **Which way round a published figure is, is written in the list.** The model once showed a pass rate as
    the risk of failing. It still decides for figures found on pages, where only the quote says it.
77. **A rough size alone never makes a goal unrealistic.** Either every step at its lowest breaks the limit,
    or the model must be doubtful too. Otherwise the verdict is "feasible with changes".
78. **Code picks between figures that count the same thing done in different ways,** such as driving tests
    booked by a school or privately, from what the plan says. If only a step mentions the other way, the
    range between them is shown. The model tied both to the same risk.
79. **Code also decides which risk a listed figure counts,** from words in the risk. The model tied a pass
    rate to the risk that the lessons cost too much. It still judges how well the figure fits.
80. **A risk that says that the deadline is missed counts as a miss,** whatever size its delay was given.
    "Cannot arrive before Sunday" was guessed as an hour, and the plan looked safe. Not when it only
    says that you do not make it and the steps need less than a quarter of the time left.
81. **The summary only hears about the recommended plan.** With the others in view, it once described the
    wrong one as recommended. The page says why the plan was picked, with a fixed text.

## Milestone 7: more sources and watched values

82. **A deadline today leaves the rest of the day,** counted as half a day. With zero days left, "buy milk
    today" was unrealistic. The hour is not used, because the same goal would get another verdict at night.
83. **A risk that only says that the time runs out is left out** when the steps need less than a quarter of
    the time. It stood as a high risk beside a high chance. It is kept if it names a cause. This replaces the
    exception in 80, and the day of the deadline is now recognised by its other names, such as "Saturday".
84. **Code decides which weather, statistics and own sources could matter,** from the words in the goal. The
    model only chooses among those, in a question of its own that is not asked when nothing fits. Earlier
    rules in the shared prompt changed the advice for goals they had nothing to do with.
85. **What a statistic means is written in a list and not by the model:** its name, unit, period and an
    explanation in both languages. A statistic is never used as a chance of success.
86. **The weather needs a place that the user has named.** It is never guessed. Up to two weeks ahead it is a
    forecast. After that it is what the same week was like in the last ten years, and it says so.
87. **The country is the one named in the goal, or else that of the computer's region.** With two countries
    in the goal, no statistic is offered.
88. **A source of the user's own is made by choosing a value from what the address answers.** Nobody has to
    write a path. A key is refused in the address itself, where it would be shown and saved.
89. **To watch a value is a standing yes to ask its source again.** The form shows what is sent and how often.
    Everything else still follows the setting for asking.
90. **A crossed limit only flags the plan.** After a new plan the limit is watched from the other side. After
    "keep the plan" it is quiet until the value has gone back and crossed again. If the value goes back
    before the user has answered, the flag goes away, because the plan is right again.
91. **Pages and usual weather cannot be watched.** A page has no fixed place for its number, and the past
    does not change.
92. **Myriad picks between sources that differ, and says which and why.** Being asked was a burden.
    The user's own words come first, then their files, then websites. Between two of a kind: official,
    not out of date, clearer, newer, and then the one found first. The other is kept beside it, and one click
    turns it around. A page that may not fit is left out in the same way. Old facts are used and marked.
    This replaces the questions in 36 and 51. A single uncertain fact or a sum from a file is still a
    question, because only the user knows, and so is a yes before anything is sent.
93. **A place must have exactly the name the user wrote,** in Swedish or English. The service also gives names
    that start the same, and Göteborg became a mountain on Svalbard.
94. **No connector for Statistics Sweden.** Eurostat has the same Swedish figures in the same form as for
    the other countries. It can be added when a figure is missed.
95. **A judgement that cannot be used does not cost the plan.** If the model says that something must
    change and also that nothing must, what code compares decides. If nothing in its answer can be used,
    the verdict is that it can't be determined, and says why. Finished plans were once thrown away.
96. **Code reads "within half a year".** The model has no unit for half a year, and wrote the time as a
    limit, so a plan of ten months was called feasible. If the model finds no deadline, code reads times
    such as "inom ett halvår" in the goal. A few days is left alone, because it is often how fast something
    has to go each time. The user sees the date and can change it.
97. **A short goal that loses a word keeps the user's own words.** "Learn guitar well enough to play five
    songs" became "play five songs", and Myriad asked which instrument. Asking the model again takes time
    and can go wrong again. A goal that also argues for itself, such as "trust me", keeps the model's words,
    because the judgement must not be swayed.
98. **A town decides the country of a statistic.** A flat in Copenhagen was given Swedish rents. Code knows
    larger cities, and for others the model copies the place from the goal and says which country it is in.
    If that is missing or does not fit, the statistic is left out. The user's own country is only used when
    no place is named. Nothing is sent to find this out, and the country is shown before the user says yes.
99. **"Before winter", written in winter, means the next one,** also when the model answers with today.
100. **A price never contradicts a limit or another shop.** A price in a shop was taken for another answer to
    "what can you pay at most" and lost to it, or replaced it. A limit is now only compared with. Prices in
    two shops are both true, so both are kept, with the name of the website. Picking one source, as in 92, is
    for sources that differ about the same thing. An open question about a price can be answered by a page,
    but never one about the user.
101. **The user's own source is always proposed when its name fits the goal.** The model often passed it
    over for an average. It still chooses when only a place or a word such as "price" is the same.
    The goal in the user's own words counts too, because the description can leave out what matters here.
102. **The weather is for the day it happens** when the goal gives one besides the deadline. The model finds
    the day, and code only uses it if it stands in the goal.
103. **A number on a page that the user linked to is used,** unless the model names a doubt. Two quotes for the
    same work were left out as uncertain without a reason, and the plan guessed the cost instead. What is
    left out because of a doubt has its own heading, apart from sources that differ.
104. **Known prices decide what a step costs, also before a shop is chosen.** With two offers and no choice, no
    single fact fitted and the plan guessed up to six times too much. A step can now name several offers, and
    its cost goes from the lowest to the highest. The rule is only sent when there are prices from websites,
    and the model is reminded once if no step uses them.
105. **What is done decides which option an amount belongs to.** "Profit if you sell unopened" was credited to
    "store it unopened", and so the wrong option was recommended.
106. **Plans are still written one after the other.** Side by side in the engine needs more memory for each
    plan and new locks around the model, and must be measured on a Mac. Measuring the risks of all plans in
    one question changes what the model sees, and so its answers. Neither was simple enough.
107. **Times in words are compared by code,** as money already was. A verdict said that 6 weeks exceeds 51 days.
    Sentences that call the shorter of two times longer are sent back, and a delivery time is checked
    against the days left without asking the model.
108. **A dearer offer needs a reason.** With two offers and no limit, the plan could pick the dearer one in silence.
    The model is asked once. If it stays with it, the step says what the other shop asks.
109. **One plan is followed at a time, and it stays the same** when a newer version is made. Otherwise the
    outcome would be compared with a plan that the user never followed.
110. **Reached, partly, missed and dropped.** Dropped goals teach nothing, because they do not say how it would have gone. Time only
    counts for goals that were finished, and cost only when it was an estimate.
111. **Corrections are pulled towards no change.** With 5 goals, 5/8 of the average is used, and it grows with more. The average is of
    ratios in logarithms, so that half and double weigh the same, and one extreme goal is capped. Only goals between a fifth and
    five times the size count.
112. **A correction must have helped before.** Each earlier goal is guessed from only the ones that ended before it. If that
    is not better than no correction, none is used, and the plan says so.
113. **The history is compared with the plan as it was before its correction.** Otherwise a good correction would look
    like good planning, and undo itself.
114. **Corrected ranges are still estimates.** A chance built on them stays a level and never becomes a percentage.
115. **The user's own share has an 80 % Wilson range,** which holds for few goals and for none or all. It affects the
    verdict from 5 goals.
116. **The model picks which goals are similar without seeing how they went,** and the choice is kept until there
    are new finished goals. Otherwise it could pick the ones that fit its answer.
117. **Lessons get a call of their own,** only when there are any. A rule in a shared prompt has changed answers for
    unrelated goals before. A lesson marks a risk that says it already, or adds one, at most two.
118. **Everything learned is shown where it is used,** with the goals behind it, and can be switched off: ranges, share
    and lessons each, and single goals.
119. **The interface decides what an exported plan says, and the backend how it looks.** The texts and the ways to write numbers are in the
    interface already. The backend writes the whole file or nothing, and only as .pdf or .md.
120. **PDF is made with ReportLab and the font Inter,** which ship with the app (Inter under the SIL Open Font License). Printing from the window
    would look different on each system. Signs that the font lacks, such as emoji, are left out.
121. **Linux uses the Vulkan build of llama.cpp,** also for NVIDIA. The project publishes no CUDA build for Linux, and Vulkan
    covers all makers and falls back to the processor.
122. **The installers are not signed or published.** That takes accounts and money, and is for the owner to decide.
123. **Linux gets a .deb and no AppImage.** An AppImage brings its own copy of the web view, which often fails to
    start on other systems than the one it was made on.
124. **With some graphics settings on Linux, pages change without a transition.** The web view crashed in a transition
    when `WEBKIT_DISABLE_COMPOSITING_MODE` or `WEBKIT_DISABLE_DMABUF_RENDERER` was set, and both are common advice for NVIDIA.
125. **The model says for every earlier goal if it is similar,** and names the kind of work first. Asked for a list, Gemma went
    by the room: 34 of 90 right ones were found, against 88 of 90 this way, with as many wrong ones.
126. **All ways in a plan are adjusted alike,** by goals that are about as large as at least one of them. One way had been made dearer
    and the other not, which could change what is recommended. Asking for goals close to every way left almost no plan adjusted,
    because doing it yourself and hiring someone often differ five to ten times.
127. **Offers are for the same thing when the shorter name fits in the longer,** without words such as "total" and "including work". The
    prices must not be more than three times apart then, and a price for only the material is another thing.
128. **A risk that costs over ten times the whole plan is asked about again,** up to twice, and then accepted. The model had sized
    "dearer than expected" for a small job at a hundred thousand or more. Code does not lower it, because an accident can cost far
    more than a cheap plan.
129. **What a page's fact is called may have numbers from its address, the goal or the question.** A price was dropped because the
    shop's name had a "two" in it.
130. **"Made 30% longer" is the change of each way's own total.** The steps of all ways are moved alike, but known times and prices, and
    what risks add, are not, so the total often changes less. Under 5% the note says that it hardly matters here.

## Milestone 9: forecasting

131. **Chronos-3 mini replaces Chronos-2, which the plan for this milestone named.** Amazon recommends the newer family instead. On
    the model's page it does better in both general tests (40.3 against 35.5 and 33.5 against 30.2, higher is better), and the file is 93 MB
    against 478 MB. It is one entry in `models.json`, and the other sizes of Chronos-3 can take its place.
132. **Chronos runs in NumPy.** The published package needs PyTorch, which is larger than the rest of Myriad. One series and the
    middle forecast need about 200 lines. They gave the same results as the published code on eight series, and the tests
    compare a tiny made-up model with saved answers from that code.
133. **LightGBM is built from source, without OpenMP.** The ready-made Mac build needs a library from Homebrew, which a user would
    have to install. Histories this short gain nothing from several threads.
134. **A model must beat four simple methods on the user's own past:** at least 5% closer, and closer in more than half of the tests.
    Otherwise the simple one is used, and the plan says so.
135. **Ranges come from the errors in the tests, not from the models.** Overlapping tests are counted as the number that would stand
    side by side, and few tests give a wider range (Student's t). Each earlier range is checked with only what was known then. If under
    6 of 10 held, no forecast is shown.
136. **The chance is a range too** (Wilson's, as for the share of reached goals), because it rests on few tests.
137. **The model picks the columns and code writes the query.** A wrong query looks as good as a right one. The model says what each series is
    before it picks, and an aim in another unit, or per month against a total, is refused.
138. **A forecast does not decide the verdict.** It is about doing nothing, and the verdict is about the plan. The step that judges the goal does not
    see it. The steps that write the plan get the numbers without the chance, and must say "if nothing changes" where they use one. A sentence in
    the summary that still does not is left out.
139. **A period without rows is zero in a list of payments, and unknown in a table with a row for each period.** Unknown ones are filled in
    from their neighbours if at most one in five is missing. Periods that have not ended are left out.
140. **Months are tried before weeks and days,** because they even out what changes from day to day. An aim per week or month decides the period.
141. **Not included:** forecasts of exchange rates and statistics, steering Chronos with text, and comparing a forecast with how it went.
    Forecasts are stored as predictions, so the last can be added.
142. **Known limit:** with little more than two years of months that both grow and follow the seasons, ranges are too narrow. In simulations they held
    about 5 times of 10 instead of 8, because the tests never saw a whole year.
143. **The model first says what kind of goal it is, without seeing the tables.** Only a number of the user's own, or a habit, gets a
    forecast. With a bank export in view, Gemma made a trip a question of the money in the account, and compared its budget with the
    salary. Asked about the goal alone, it sorted 12 of 12 right. A budget is never something to reach.
144. **Code says when numbers are no balance.** If each is unlike the one before (a correlation under 0.4), "the latest value" is refused, and so is
    the average if it is money. Gemma took the amount saved in the last month for the savings so far. A number read from the column itself is neither an aim nor a start.
145. **A refused aim comes with the way to count that fits it.** "Choose another fact" made Gemma drop a correct aim per month. If it compares
    with nothing although the goal has a number in the same unit, it is asked once.
146. **A goal without a usable time has no deadline.** After three tries the goal failed, for "from this summer". Now the user sees that there is no deadline and can add one.
147. **A model may be too young for the first tests.** The best simple method stands in for it there, and the two are compared where both could
    try, on at least two tests side by side.
148. **Ranges that held in 6 of 10 tests are still shown.** In simulations with random walks and noise, asking for 7 of 10 hid more forecasts, and those
    that were left held no more often (75 to 87% either way).

## After milestone 9: how goals and files are read

149. **A time that depends on the user's age is no deadline until the age is known.** "Before I turn 40" became a guessed year. Now it is a limit,
    there is no deadline, and Gemma asks for the age. A date beside the age, as in "before I turn 40 in June 2029", is kept.
150. **"By December", written on the last day of December, means the next one.** A day, a year or "the end of" beside the month keeps today.
151. **What each month gave is not what there is.** A sum or the latest value of such amounts is refused as savings or a balance, by the same
    measure as for forecasts (144).
152. **A question about now, or an average of numbers that have moved more than 15%, is answered from the last half year of a longer table.** The
    average over five years was given as the number of orders now.
153. **The model sees the smallest, largest and average value of whole-number columns too.** They were missing for the most common type.
154. **A plan with the same step three times or more is written again.** Twice can be meant.
155. **What a table shows per month is no limit for what the user can do.** It was taken as a ceiling, and a goal that could be reached became
    "impossible". A broken check on such an average is now only a warning, and it is left out when the user's own number is enough for the same
    target. "How much can you save?" is asked, also when a table shows what has been saved.
156. **An opinion that there is too little is not accepted when the sums say there is enough.** That is when a calculation until the deadline
    is met, or a forecast reaches the target with a chance of at least two in three at its low end. If nothing else was wrong, the goal counts
    as within reach. This is the only way a forecast touches a verdict. Other reasons, such as a locked account, still count.
157. **An average that is counted in two slightly different ways is one fact.** The same rows of the same file, and at most 5% apart.
158. **Steps have no numbers from a forecast.** "Exceed 217 orders if nothing changes" mixed up where it is heading with the target.
159. **When a repair is an option, its age is asked and the next repair counts.** Gemma asked about prices alone and repaired a washing machine of
    14 years that had failed three times. The rule is only sent when an option is a repair, so that other choices are not changed by it.
160. **What something costs is not read as the most the user can pay.** Gemma marked both prices as a spending limit, and the lower one became
    the budget.
161. **A forecast is never written as what a plan leads to, also with "if nothing changes" beside it.** A way that saves more had the same result
    as doing nothing.
162. **When using a thing makes it worth less, the most the user would accept to lose is asked.** Gemma asked how much they would enjoy it, and
    "somewhat" was enough for a loss of 4 300. Code compares the loss with the answer. It is asked only when the value before
    and after is known. Asked first, it took the place of what was paid. A reason may not say that an unknown loss is within a limit.
163. **When an option is to sell, code asks what was paid.** Gemma asked on some dates and not on others, and the advice changed with it: right in
    all 8 runs that asked, wrong in all 8 that did not. The question is the same every time, and "I don't know" is an answer.
164. **The most the user would pay to try a thing is the same question as the most they would lose on it.** Only one of them is asked.
165. **What was paid is not asked about something inherited, given or home-made, or between two ways to sell.** It took the place of a better
    question about an inherited watch. What the user wrote is searched too, because the description of the goal leaves words out.
166. **What a thing is worth after use is asked once, and a profit is calculated and not asked for.** What profit the user wants is still asked.
167. **What would be lost is never used as the most the user would accept to lose.** Gemma asked "How much would you lose if you opened it?",
    got 2 300, and the advice was that the real loss of 4 300 "exceeds your limit". Only a question that asks what the user accepts, can afford
    or would lose at most gives a limit, and the limit is asked also when the loss was. The loss is not asked when code can calculate it.
168. **A question is only dropped as known when it asks for the amount.** "How much would you value the experience?" and "How important is the
    profit to you?" are about what the user wants, and often decide.
169. **That nothing was paid must be said about the thing itself.** "The shop gave me a discount" and "I make 30 000 a month" counted as given and
    home-made. Text that also says that it was bought counts as bought, because one question too many does less harm than a missing price.
170. **Things bought beside what is tried are not part of the loss.** "How much would you spend on film and accessories?" was dropped as
    another way to ask for the most to lose.
171. **Between keeping and selling, a question about "your shares" asks for all of them together.** Only the unit said "per share", so the answer
    for all of them was read as the price of one, and nobody asked how many there are. The question now says "all of them together".
172. **When no answer could be used, the log says what kind of problem each attempt had.** Empty fields, wrong shape, cut off, content or
    wording, and never the text itself, because it can quote the user.
