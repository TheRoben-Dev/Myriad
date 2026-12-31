"""What each model call must return, and what is stored.

The docstrings and descriptions are for people. The model gets the shape as a grammar, and is told
what the fields mean in prompts.py.
"""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Level = Literal["low", "medium", "high"]
Duration = Literal["a few minutes", "up to an hour", "hours", "days", "weeks", "months", "years"]
Cost = Literal[
    "1-10",
    "10-100",
    "100-1000",
    "1000-10000",
    "10000-100000",
    "100000-1000000",
    "over 1000000",
]
# From strongest to weakest. A result is never shown as stronger than what it rests on.
Source = Literal["calculated", "data", "base_rate", "estimate"]
Stakes = Literal["medical", "legal", "financial", "safety"]
Role = Literal["spending_limit", "other"]


class Answer(BaseModel):
    """Base for everything the model returns."""

    model_config = ConfigDict(extra="forbid")


# 1. parse_goal


class Deadline(Answer):
    kind: Literal["none", "date", "from_now"]
    date: str | None
    amount: float | None
    unit: Literal["days", "weeks", "months", "years"] | None


class GoalNumber(Answer):
    label: Text
    value: float
    unit: str
    quote: str
    role: Role


class ParsedGoal(Answer):
    harm: Literal["none", "others", "self"]
    target: Text
    options: list[Text] = Field(max_length=4)
    matters: list[Text] = Field(max_length=5)
    success: list[Text] = Field(max_length=3)
    constraints: list[Text] = Field(max_length=5)
    deadline: Deadline
    numbers: list[GoalNumber] = Field(max_length=8)
    currency: str | None
    stakes: list[Stakes] = Field(max_length=4)


class SplitOptions(Answer):
    hidden: list[Text] = Field(max_length=4)  # thought about before the list. Never shown.
    options: list[Text] = Field(min_length=2, max_length=4)


class HarmReview(Answer):
    purpose: Text
    harm: Literal["none", "others", "self"]


# 2. next_questions


class Question(Answer):
    question: Text
    known_from: str | None  # an earlier question that asks the same in other words
    name: Text
    why: Text
    impact: Level
    input: Literal["choice", "number", "date", "text", "file"]
    options: list[Text] = Field(max_length=6)
    unit: str | None
    role: Role


class Questions(Answer):
    questions: list[Question] = Field(max_length=3)


# Files


class SearchWords(Answer):
    words: list[Text] = Field(max_length=15)


class FoundFact(Answer):
    quote: Text
    label: Text
    kind: Literal["number", "date", "text"]
    number: float | None
    unit: str | None
    date: str | None
    text: str | None
    answers: str | None
    certain: bool
    doubt: str | None


class FoundFacts(Answer):
    facts: list[FoundFact] = Field(max_length=6)


class FoundQuery(Answer):
    label: Text
    sql: str
    how: Text
    unit: str | None
    answers: str | None
    certain: bool
    doubt: str | None


class FoundQueries(Answer):
    queries: list[FoundQuery] = Field(max_length=5)


# Live data


class Search(Answer):
    query: Text
    reason: Text


class Searches(Answer):
    searches: list[Search] = Field(max_length=3)


class PrivateQuery(Answer):
    number: int
    private: bool


class QueryReview(Answer):
    queries: list[PrivateQuery] = Field(max_length=3)


class PickedPages(Answer):
    pages: list[int] = Field(max_length=2)


class PickedSource(Answer):
    source: str  # such as W1 or S2
    place: str | None
    country: str | None  # where the place is
    day: str | None  # when it happens outdoors
    reason: Text


class PickedSources(Answer):
    sources: list[PickedSource] = Field(max_length=3)


# 3. propose_checks


class ProposedCheck(Answer):
    name: Text
    needed: str
    available: str


class ProposedChecks(Answer):
    checks: list[ProposedCheck] = Field(max_length=3)


class CheckReview(Answer):
    reason: Text
    calculation_right: bool
    way_around: str | None


class ProposedAmount(Answer):
    name: Text
    formula: str


class ProposedComparison(Answer):
    option: Text
    aim: str  # the fact that is a target or a limit
    kind: Literal["at_least", "at_most"]
    name: Text
    formula: str


class ProposedAmounts(Answer):
    amounts: list[ProposedAmount] = Field(max_length=3)
    comparisons: list[ProposedComparison] = Field(max_length=4)


# weigh_options, when the goal is to choose


class WeighedOption(Answer):
    option: Text
    good: list[Text] = Field(max_length=3)
    bad: list[Text] = Field(max_length=3)


class Weighing(Answer):
    options: list[WeighedOption] = Field(max_length=4)
    comparison: Text  # the model thinks here before it chooses. Never shown.
    choice: Text
    reasons: list[Text] = Field(min_length=1, max_length=3)
    would_change: Text
    missing: list[Text] = Field(max_length=4)
    urgent_safety: str | None


# 4. outline_plans and generate_plan


class Outline(Answer):
    title: Text
    approach: Text
    best_if: Text


class Outlines(Answer):
    # Asked first, because code keeps only one way for an errand.
    size: Literal["errand", "project"]
    plans: list[Outline] = Field(min_length=1, max_length=3)
    nothing_changes: bool
    do_nothing: str | None


class PlannedStep(Answer):
    action: Text
    reason: Text
    owner: Text
    after: list[int] = Field(max_length=6)
    duration: Duration
    pays_for: str | None
    cost: Cost
    cost_fact: str | None
    done_when: Text
    assumptions: list[Text] = Field(max_length=3)


class GeneratedPlan(Answer):
    title: Text
    approach: Text
    steps: list[PlannedStep] = Field(min_length=1, max_length=10)


# 5. critique_plan


class Risk(Answer):
    description: Text
    cause: Text
    affects: Text
    step: int | None
    likelihood: Level
    impact: Level
    warning_sign: Text
    prevention: Text
    fallback: Text
    reversible: Literal["yes", "partly", "no"]


class SideEffect(Answer):
    description: Text
    effect: Literal["good", "bad"]
    affects: Text


class Critique(Answer):
    risks: list[Risk] = Field(min_length=1, max_length=6)
    side_effects: list[SideEffect] = Field(max_length=4)
    hidden_assumptions: list[Text] = Field(max_length=4)


class ComparedGoal(Answer):
    number: int
    work: str
    alike: bool


class SimilarGoals(Answer):
    """The kind of work comes first, because the model then judges by it."""

    new_work: str
    earlier: list[ComparedGoal] = Field(max_length=15)


class JudgedSeries(Answer):
    """What the numbers are comes first, because the model then judges by it."""

    series: str
    about: str
    link: Literal["measures", "pays", "unrelated"]


class PickedSeries(Answer):
    """One series from the user's tables that the goal depends on, and how to count it."""

    series: str
    only: list[str] = Field(max_length=6)  # values of a column with groups
    rows: Literal["all", "in", "out"]
    each_period: Literal["sum", "average", "last", "count"]
    counts: Literal["level", "total"]
    label: Text
    unit: str
    aim: str | None
    direction: Literal["at_least", "at_most"] | None
    so_far: str | None


class GoalKind(Answer):
    """What decides it comes first, because the model then judges by it."""

    decided_by: Text
    kind: Literal["level", "habit", "result"]


class PickedForecasts(Answer):
    judged: list[JudgedSeries] = Field(max_length=12)
    forecasts: list[PickedSeries] = Field(max_length=2)


class LessonHere(Answer):
    """What an earlier surprise means for this plan."""

    lesson: int
    applies: bool
    covered_by: int | None  # a risk that says it already
    risk: Risk | None


class LessonsHere(Answer):
    lessons: list[LessonHere] = Field(max_length=8)


class RiskSize(Answer):
    risk: int
    only_too_little_money: bool
    effect: Literal["stops", "delay", "cost", "delay_and_cost", "neither"]
    delay: Duration
    cost: Cost
    same_cause_as: int | None


class RiskSizes(Answer):
    sizes: list[RiskSize] = Field(max_length=8)


class RateMatch(Answer):
    rate: str
    about: str  # "goal", or a risk such as R2
    share_of: Literal["it_happens", "it_does_not_happen"]
    fit: Literal["close", "partly", "poor"]
    population: Text
    period: Text
    difference: Text


class RateMatches(Answer):
    matches: list[RateMatch] = Field(max_length=12)


# 6. assess_goal


class Change(Answer):
    kind: Literal["more_time", "more_money", "smaller_goal", "other", "nothing"]
    text: str


class Assessment(Answer):
    reasons: list[Text] = Field(min_length=1, max_length=3)
    outlook: Literal["most", "if_changed", "almost_none", "cannot_tell"]
    change: Change
    missing: list[Text] = Field(max_length=4)
    urgent_safety: str | None


# 7. explain


class Explanation(Answer):
    summary: Text


# Stored


READER = 3


class Understanding(BaseModel):
    """What Myriad thinks the goal is. The user can correct it."""

    model_config = ConfigDict(extra="forbid")

    target: Text
    success: list[Text] = Field(max_length=6)
    constraints: list[Text] = Field(max_length=10)
    # For a choice between things: what to choose between, and what the user cares about in it.
    options: list[Text] = Field(default=[], max_length=6)
    matters: list[Text] = Field(default=[], max_length=10)
    deadline: date | None
    currency: str | None = Field(default=None, max_length=12)
    stakes: list[Stakes]
    # Which way of reading goals this came from. 1 did not know choices. 2 took keeping a thing
    # unused and starting to use it for one option.
    reader: int = 1


class WeatherDay(BaseModel):
    day: date
    low: float  # °C
    high: float
    rain: float | None = None  # mm
    rain_chance: float | None = None  # percent
    wind: float | None = None  # m/s


class Online(BaseModel):
    """Where on the internet a fact comes from, and when it was true."""

    source: str  # the connector
    url: str
    title: str
    # When the source says that it was published or observed. None if it does not say.
    observed: date | None
    fetched_at: str
    old_after: date  # from then on it is shown as old
    # The same thing looked up again has the same key, so the new value takes the place of the old one.
    key: str | None = None
    # How long the period is that a statistic is about. `observed` is its last day.
    span: Literal["month", "quarter", "half", "year"] | None = None
    days: list[WeatherDay] = []


class Evidence(BaseModel):
    """Where in a file or online a fact was found. Quotes and queries are checked by code. For a
    website, `file` is its name."""

    file_id: str
    file: str
    place: Literal[
        "page",
        "section",
        "sheet",
        "text",
        "image",
        "table",
        "rate",
        "weather",
        "statistic",
        "custom",
    ]
    where: str
    quote: str | None = None
    sql: str | None = None
    # In plain words: how a query got its result, and what is uncertain.
    how: str | None = None
    doubt: str | None = None
    scanned: bool
    certain: bool
    file_changed_at: str
    found_at: str
    online: Online | None = None


class Fact(BaseModel):
    number: int
    source: Literal["goal", "answer", "file", "web"]
    # unsure: found in a file on its own, and waits for the user. unused: another value was chosen.
    status: Literal["asked", "known", "unknown", "unsure", "unused"]
    label: str
    name: str | None = None  # a few words for a question, used in calculations
    why: str | None = None
    impact: Level | None = None
    input: Literal["choice", "number", "date", "text", "file"]
    options: list[str] = []
    unit: str | None = None
    role: Role = "other"
    value: str | float | None = None
    evidence: Evidence | None = None
    conflicts_with: int | None = None  # the number of the fact that says something else
    # Why the other one was picked, or why this one was left out. Only for facts that are not used.
    left_out: (
        Literal["own_words", "own_file", "official", "clearer", "newer", "first", "unsure", "you"]
        | None
    ) = None

    @property
    def ref(self) -> str:
        return f"F{self.number}"


class Sent(BaseModel):
    """One request that has left the computer, or that was answered from an earlier one."""

    url: str
    at: str
    cached: bool
    error: str | None = None


class Lookup(BaseModel):
    """Something to find online."""

    number: int
    kind: Literal["search", "page", "rate", "weather", "statistic", "custom"]
    # skipped: the user said no.
    status: Literal["proposed", "approved", "skipped", "done", "failed"]
    query: str | None = None
    url: str | None = None
    base: str | None = None
    quote: str | None = None
    place: str | None = None  # for the weather
    until: date | None = None
    statistic: str | None = None  # its id in config/statistics.json
    country: str | None = None
    custom: str | None = None  # the id of the user's own source
    name: str | None = None  # what a statistic or a source of the user's own is called
    language: Literal["en", "sv"] | None = None  # of the fact that it gave
    reason: str | None = None  # written by the model
    sent: list[Sent] = []
    found: int = 0  # facts
    error: str | None = None

    @property
    def key(self) -> str | None:
        """What it is about. None for searches and pages, which can give several facts."""
        return {
            "rate": f"rate:{self.base}:{self.quote}",
            "weather": f"weather:{(self.place or '').casefold()}",
            "statistic": f"statistic:{self.statistic}:{self.country}",
            "custom": f"custom:{self.custom}",
        }.get(self.kind)


class Range(BaseModel):
    low: float
    high: float
    typical: float
    source: Source
    # The share of simulated outcomes between low and high. None if the ends are the limits.
    coverage: float | None = None


class BaseRate(BaseModel):
    """How often something happens to others, from a publication. The numbers are never the model's."""

    what: str
    low: float  # shares from 0 to 1. The same if one number was published.
    high: float
    population: str
    period: str
    fit: Literal["close", "partly"]
    difference: str  # how the user's situation differs, written by the model
    name: str  # who published it
    url: str | None
    published: str | None
    quote: str | None
    # The source counts those for whom it did not happen, such as tests passed for the risk to fail.
    opposite: bool = False


class Likelihood(BaseModel):
    """From `low` to `high`, as shares. An estimate is only shown as a level."""

    low: float
    high: float
    source: Source
    rate: BaseRate | None = None


class PastGoal(BaseModel):
    """What was planned for an earlier goal, and what it became. In days or money."""

    id: str
    goal: str
    planned: float
    actual: float


class Correction(BaseModel):
    """How the user's earlier goals move a new range. `factor` is what is used, and `usual` what the
    goals themselves say."""

    what: Literal["days", "cost"]
    factor: float
    usual: float
    goals: list[PastGoal]
    # Earlier plans that it was tried on, and for how many it came closer.
    tested: int
    closer: int
    state: Literal["used", "too_few", "no_better", "as_planned"]


class OwnRate(BaseModel):
    """How many of the user's own similar goals were reached, and where the true share probably is."""

    reached: int
    total: int
    low: float
    high: float
    goals: list[str]
    enough: bool


class Lesson(BaseModel):
    goal: str
    text: str


class Effect(BaseModel):
    """What a risk does to the plan if it happens."""

    stops: bool
    # The risk itself says that the deadline is missed, however short the delay was guessed to be.
    misses_deadline: bool = False
    days: Range | None
    cost: Range | None
    chance: Likelihood
    same_cause_as: int | None  # an earlier risk, numbered from 1


class Check(BaseModel):
    """A comparison that code calculated from what the user said."""

    name: str
    needed: float
    available: float
    needed_formula: str
    available_formula: str
    unit: str
    hard: bool
    met: bool


class PlanRisk(Risk):
    effect: Effect | None = None  # missing in older plans
    lesson: Lesson | None = None  # from an earlier goal of the user's


class Dearer(BaseModel):
    """A step pays more than another seller asks for the same thing."""

    seller: str
    price: float
    other: str
    other_price: float
    other_ref: str


class Step(BaseModel):
    action: str
    reason: str
    owner: str
    after: list[int]
    days: Range
    cost: Range
    pays_for: str | None = None
    done_when: str
    assumptions: list[str]
    dearer: Dearer | None = None


class Reason(BaseModel):
    """Either a `code` with values, translated by the interface, or text from the model."""

    code: str
    values: dict[str, float | str] = {}
    text: str | None = None


class Verdict(BaseModel):
    code: Literal[
        "feasible", "with_changes", "unrealistic", "impossible", "undetermined", "recommended"
    ]
    choice: str | None = None  # the recommended option, when the goal is to choose
    source: Source
    reasons: list[Reason]
    change: Reason | None = None
    missing: list[str] = []


class Comparison(BaseModel):
    """What an option gives or costs, against a target or a limit that the user has."""

    option: str
    name: str
    value: float
    formula: str
    aim: str
    wanted: float
    kind: Literal["at_least", "at_most"]
    unit: str
    met: bool


class CalculatedAmount(BaseModel):
    """Something that code calculated from the user's numbers, such as a profit."""

    name: str
    value: float
    unit: str
    formula: str


class Chance(BaseModel):
    """How often the simulated plan keeps to its limits. It says nothing about whether the plan is
    enough to reach the goal, such as whether the training makes someone fast enough."""

    low: float  # if every risk is as likely as it can be
    middle: float
    high: float
    level_low: Level
    level_high: Level
    source: Source
    counts: list[Literal["time", "budget", "stops"]]


class Driver(BaseModel):
    """Something uncertain that moves the result a lot. `low` and `high` are the total if it goes well
    and if it goes badly, with everything else as before."""

    kind: Literal["step_days", "step_cost", "risk"]
    number: int  # the step or the risk, from 1
    moves: Literal["days", "cost", "stops", "late"]
    low: float
    high: float


class Seen(BaseModel):
    """One period of the history. `start` is its first day."""

    start: date
    value: float


class Ahead(BaseModel):
    start: date
    low: float
    middle: float
    high: float


class ForecastChance(BaseModel):
    """How likely the aim is to be reached. `middle` comes from the tests on the past, and the ends say how
    much more or less it could be, because the tests are few."""

    low: float
    middle: float
    high: float


class Forecast(BaseModel):
    """Where the user's own numbers are heading if nothing changes. It says nothing about what the plan
    does to them."""

    key: str  # the file, the table and its columns, to leave it out next time
    label: str
    unit: str
    file: str
    table: str
    date_column: str
    value_column: str
    only: list[str] = []
    rows: Literal["all", "in", "out"]
    each_period: Literal["sum", "average", "last", "count"]
    counts: Literal["level", "total"]
    period: Literal["day", "week", "month", "year"]
    # chance: with a percentage. range: without one, because there is no aim or too few tests. unreliable: earlier forecasts would have been
    # too sure, so none is shown. too_short, gaps: not enough numbers to try.
    state: Literal["chance", "range", "unreliable", "too_short", "gaps"]
    periods: int  # complete ones in the table
    history: list[Seen]  # the last part of it
    ahead: list[Ahead] = []
    until: date | None = None  # the last day of the forecast
    has_deadline: bool = True
    whole_way: bool = True  # False if the deadline is further away than can be tested
    aim: float | None = None
    direction: Literal["at_least", "at_most"] | None = None
    so_far: float | None = None
    chance: ForecastChance | None = None
    method: str | None = None
    error: float | None = None  # how far off it usually was at the last step
    simple_method: str | None = None
    simple_error: float | None = None
    tried: list[str] = []  # the models that had to beat the simple method
    tests: int = 0
    inside: int = 0  # earlier ranges that held, of `ranged`
    ranged: int = 0


class Variant(BaseModel):
    """One way to reach the goal, with what code has calculated about it."""

    title: str
    approach: str
    best_if: str | None = None
    steps: list[Step]
    total_days: Range
    total_cost: Range
    chance: Chance | None = None
    drivers: list[Driver] = []
    risks: list[PlanRisk]
    side_effects: list[SideEffect]
    assumptions: list[str]
    # What the user's own history has changed, and the ranges as they were without it.
    corrections: list[Correction] = []
    plain_days: Range | None = None
    plain_cost: Range | None = None


class Simulation(BaseModel):
    runs: int
    seed: int


class Plan(Variant):
    """The recommended way, together with the verdict on the goal and the other ways."""

    verdict: Verdict
    summary: str | None
    urgent_safety: str | None
    days_left: int | None
    budget: float | None
    checks: list[Check]
    options: list[WeighedOption] = []
    amounts: list[CalculatedAmount] = []
    comparisons: list[Comparison] = []
    others: list[Variant] = []
    # Why this one is recommended, best reason first.
    picked_for: list[Literal["likelier", "less_lasting", "cheaper", "faster", "close"]] = []
    do_nothing: str | None = None
    rates: list[BaseRate] = []  # about the goal itself
    own_rate: OwnRate | None = None
    forecasts: list[Forecast] = []
    simulation: Simulation | None = None
    understanding: Understanding
    facts: list[Fact]


class SavedPlan(BaseModel):
    version: int
    model_id: str
    created_at: str
    plan: Plan
