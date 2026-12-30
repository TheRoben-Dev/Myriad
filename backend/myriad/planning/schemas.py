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
    success: list[Text] = Field(min_length=1, max_length=3)
    constraints: list[Text] = Field(max_length=5)
    deadline: Deadline
    numbers: list[GoalNumber] = Field(max_length=8)
    currency: str | None
    stakes: list[Stakes] = Field(max_length=4)


class HarmReview(Answer):
    purpose: Text
    harm: Literal["none", "others", "self"]


# 2. next_questions


class Question(Answer):
    question: Text
    why: Text
    impact: Level
    input: Literal["choice", "number", "date", "text"]
    options: list[Text] = Field(max_length=6)
    unit: str | None
    role: Role


class Questions(Answer):
    questions: list[Question] = Field(max_length=3)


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


class Understanding(BaseModel):
    """What Myriad thinks the goal is. The user can correct it."""

    model_config = ConfigDict(extra="forbid")

    target: Text
    success: list[Text] = Field(max_length=6)
    constraints: list[Text] = Field(max_length=10)
    deadline: date | None
    currency: str | None = Field(default=None, max_length=12)
    stakes: list[Stakes]


class Fact(BaseModel):
    number: int
    source: Literal["goal", "answer"]
    status: Literal["asked", "known", "unknown"]
    label: str
    why: str | None = None
    impact: Level | None = None
    input: Literal["choice", "number", "date", "text"]
    options: list[str] = []
    unit: str | None = None
    role: Role = "other"
    value: str | float | None = None

    @property
    def ref(self) -> str:
        return f"F{self.number}"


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
    code: Literal["feasible", "with_changes", "unrealistic", "impossible", "undetermined"]
    source: Literal["calculated", "estimate"]
    reasons: list[Reason]
    change: Reason | None = None
    missing: list[str] = []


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
