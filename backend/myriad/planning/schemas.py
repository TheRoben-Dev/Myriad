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


# 4. generate_plan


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


class Online(BaseModel):
    """Where on the internet a fact comes from, and when it was true."""

    source: str  # the connector
    url: str
    title: str
    # When the source says that it was published or observed. None if it does not say.
    observed: date | None
    fetched_at: str
    old_after: date  # from then on it is shown as old


class Evidence(BaseModel):
    """Where in a file or online a fact was found. Quotes and queries are checked by code. For a
    website, `file` is its name."""

    file_id: str
    file: str
    place: Literal["page", "section", "sheet", "text", "image", "table", "rate"]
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
    # unsure: found in a file, and waits for the user. unused: another value was chosen.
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
    kind: Literal["search", "page", "rate"]
    # skipped: the user said no.
    status: Literal["proposed", "approved", "skipped", "done", "failed"]
    query: str | None = None
    url: str | None = None
    base: str | None = None
    quote: str | None = None
    reason: str | None = None  # written by the model, for a search
    sent: list[Sent] = []
    found: int = 0  # facts
    error: str | None = None

    @property
    def wanted(self) -> dict:
        """The input of its connector."""
        return {
            "search": {"query": self.query},
            "page": {"url": self.url},
            "rate": {"base": self.base, "quote": self.quote},
        }[self.kind]


class Range(BaseModel):
    low: float
    high: float
    typical: float
    source: Literal["calculated", "estimate"]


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
    source: Literal["calculated", "estimate"]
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


class Plan(BaseModel):
    verdict: Verdict
    summary: str | None
    urgent_safety: str | None
    title: str
    approach: str
    steps: list[Step]
    total_days: Range
    total_cost: Range
    days_left: int | None
    budget: float | None
    checks: list[Check]
    options: list[WeighedOption] = []
    amounts: list[CalculatedAmount] = []
    comparisons: list[Comparison] = []
    risks: list[Risk]
    side_effects: list[SideEffect]
    assumptions: list[str]
    understanding: Understanding
    facts: list[Fact]


class SavedPlan(BaseModel):
    version: int
    model_id: str
    created_at: str
    plan: Plan
