"""The steps from a goal to a plan. Each function is one step or a small group of them."""

import logging
import re
import threading
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

from ..config.estimates import COSTS, QUESTIONS_MAX, QUESTIONS_PER_ROUND, RISK_COST_MAX, RUNS, SEED
from ..config.forecast import FORECASTS_MAX
from ..config.learning import NEW_RISKS_MAX
from ..config.live import PAGES_PER_SEARCH, RESULTS_SHOWN, SEARCHES_MAX
from ..files.tables import BadQuery
from ..forecast.methods import Method
from ..inference.base import Cancelled
from ..inference.runtime import Runtime
from ..live.connectors.page import Page
from ..live.search import Result
from ..models import ModelError
from . import prompts, series
from .ask import ask
from .calculate import (
    BadFormula,
    cost_facts,
    deadline_date,
    effects,
    numeric_values,
    only_repeats_deadline,
    plenty_of_time,
    run_check,
    size,
    steps_with_ranges,
    time_left,
)
from .compare import (
    GAIN,
    asks_loss_again,
    asks_loss_known,
    asks_loss_limit,
    asks_profit_known,
    asks_worth_used_again,
    belongs_to,
    calculated,
    compared,
    is_aim,
    is_loss_limit,
    loss_is_known,
    misnamed,
)
from .currencies import RATE_LABEL, compares_without_rate, foreign, is_cost_in, rates_missing
from .evidence import (
    Search,
    asks_for_limit,
    asks_what_is_possible,
    is_history,
    shop_price,
    written_out,
)
from .learning import Past, scaled
from .nothing import adds_something
from .numbers import numbers_in, percentages, unsupported
from .offers import dearer
from .periods import (
    next_month_like,
    next_season,
    periods_in,
    time_given,
    too_short,
    unknown_birthday,
)
from .pick import pick
from .privacy import private_details
from .rates import base_rate, between, candidates, for_plan
from .schemas import (
    READER,
    Answer,
    Assessment,
    BaseRate,
    CalculatedAmount,
    Change,
    Check,
    CheckReview,
    Comparison,
    Critique,
    Deadline,
    Explanation,
    Fact,
    Forecast,
    GeneratedPlan,
    GoalKind,
    GoalNumber,
    HarmReview,
    Lesson,
    LessonsHere,
    Outline,
    Outlines,
    ParsedGoal,
    PickedForecasts,
    PickedPages,
    PickedSeries,
    PickedSource,
    PickedSources,
    Plan,
    PlanRisk,
    ProposedAmounts,
    ProposedChecks,
    QueryReview,
    Question,
    Questions,
    RateMatches,
    Reason,
    RiskSize,
    RiskSizes,
    Role,
    Searches,
    SimilarGoals,
    Simulation,
    SplitOptions,
    Step,
    Understanding,
    Variant,
    Verdict,
    Weighing,
)
from .schemas import Search as WebSearch
from .simulate import shortest, simulate
from .sources import Option, countries_in, in_country
from .times import waiting_check, wrong_times
from .units import amount, is_calendar, with_period
from .verdict import blocker, budget_of, decide, denied, reached, recommend

log = logging.getLogger(__name__)


def _texts(value) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Answer):
        for name in type(value).model_fields:
            if name not in ("cost_fact", "comparison"):  # never shown to the user
                yield from _texts(getattr(value, name))
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def _payable(facts: list[Fact], currency: str) -> set[str]:
    """The facts that can be what a step costs."""
    return {
        f.ref
        for f in facts
        if f.status == "known"
        and f.role != "spending_limit"
        and isinstance(f.value, int | float)
        and f.value >= 0
        and is_cost_in(f.unit, currency)
    }


def supported_numbers(understanding: Understanding, facts: list[Fact], today: date) -> set[float]:
    """The numbers a text may contain: from the goal, the answers and the calendar."""
    allowed: set[float] = set()
    texts = [
        understanding.target,
        *understanding.success,
        *understanding.constraints,
        *understanding.options,
        *understanding.matters,
    ]
    for fact in facts:
        texts.append(fact.label)
        if fact.status == "known":
            texts.append(str(fact.value))
            if isinstance(fact.value, int | float):
                # Also as it is written to the model, which may be rounded.
                allowed |= {float(fact.value), float(prompts.number_text(fact.value))}
        if fact.unit:
            texts.append(fact.unit)
    for text in texts:
        allowed |= numbers_in(text)
    for day in filter(None, (today, understanding.deadline)):
        allowed |= {day.year, day.month, day.day}
    if understanding.deadline:
        allowed.add((understanding.deadline - today).days)
    return allowed


def named(answer) -> list[str]:
    """Names of facts mean nothing to the user."""
    found = {m for text in _texts(answer) for m in re.findall(r"\b(?:F\d+|TIME_LEFT)\b", text)}
    return [f"Do not write {name} in the texts. Say what it is." for name in sorted(found)]


def made_up_percentages(answer, allowed: set[float]) -> list[str]:
    found = [p for text in _texts(answer) for p in percentages(text)]
    return [f"Remove the percentage {p}" for p in found if not numbers_in(p) <= allowed]


def invented(answer, allowed: set[float], *, fields: str = "the texts") -> list[str]:
    if problems := named(answer):
        return problems
    texts = [*_texts(answer)]
    found = {n for text in texts for n in unsupported(text, allowed)}
    return made_up_percentages(answer, allowed) + [
        f"The number {n} in {fields} is not in the facts. Remove it." for n in sorted(found)
    ]


def wrong_in(answer, days_left: float | None) -> list[str]:
    """Sentences that call the shorter of two times the longer one."""
    return [p for text in _texts(answer) for p in wrong_times(text, days_left)]


_UNCHANGED = re.compile(
    r"\b(?:nothing (?:else )?changes|no changes?|without (?:any |a )?changes?|unchanged|"
    r"as (?:before|now|usual|today)|carr(?:y|ies) on|keeps? (?:going|on)|continu\w+|"
    r"current (?:pace|rate|trend|habits)|(?:inget|ingenting|inte|inga|utan) (?:\w+ )?(?:ändra|förändr)\w*|oförändra\w*|"
    r"fortsätt\w*|som (?:förut|nu|hittills|vanligt|idag)|nuvarande (?:takt|trend|vanor))\b",
    re.IGNORECASE,
)
# "This will result in 114 000 if nothing changes" gives the plan what comes without it.
_RESULT = re.compile(
    r"\b(?:(?:this|that|which|it|the plan|(?:this|the) (?:way|approach)) (?:will |would |should )?"
    r"(?:results?|leads?|gives?|brings?|gets?|means|takes?)|(?:results?|resulting|leads?|leading) (?:in|to)|"
    r"(?:det|detta|vilket|som|planen) (?:kommer (?:att )?|skulle |ska )?(?:ger?|leder?|resulterar?|innebär)|"
    r"(?:resulterar?|leder?) (?:i|till))\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÅÄÖ])")


def _ends(forecast: Forecast) -> tuple[float, float, float]:
    end = forecast.ahead[-1]
    return end.low, end.middle, end.high


def taken_as_effect(sentence: str, coming: set[float]) -> bool:
    """A number from a forecast without the words that say what it is about, or as the result of a plan."""
    return bool(numbers_in(sentence) & coming) and bool(
        _RESULT.search(sentence) or not _UNCHANGED.search(sentence)
    )


def as_effect(answer, coming: set[float]) -> list[str]:
    wrong = any(
        taken_as_effect(s, coming) for text in _texts(answer) for s in _SENTENCE.split(text)
    )
    return (
        [
            (
                'Say "if nothing changes", once, in every sentence with a number from <if_nothing_changes>, and never '
                "give it as the result of a plan or a step. What a plan leads to is not calculated"
            )
        ]
        if wrong
        else []
    )


# The start of every month in English and Swedish, and no unit at all.
_MONTHS = ("", "jan", "feb", "mar", "apr", "may", "maj", "jun", "jul", "aug", "sep", "oct", "okt",
           "nov", "dec")  # fmt: skip
_CURRENCY = re.compile(
    r"[$€£¥₹]|(?i:\b\d*(?:kr|kronor|sek|nok|dkk|eur|euros?|usd|dollars?|bucks|gbp|pounds?|pund|chf|francs?|"
    r"yen|jpy|zloty|pln|rupees?|inr|cad|aud)\b)"
)
_DATE_UNIT = re.compile(
    r"yyyy|åååå|mm-dd|^(?:the )?(?:date|datum|year|år|calendar year)$", re.IGNORECASE
)
_DATE_TEXT = re.compile(
    r"\d{4}-\d\d(?:-\d\d)?|\d{1,2}[./]\d{1,2}(?:[./ -]\d{2,4})?|"
    r"(?:\d{1,2}(?:st|nd|rd|th|:?e)?\s+(?:of\s+)?)?\b(?:jan|feb|mar|apr|maj|may|jun|jul|aug|sep|o[ck]t|nov|dec)[a-zåäö]*"
    r"\.?(?:\s+\d{1,2}(?:st|nd|rd|th)?\b)?(?:,?\s+\d{4})?",
    re.IGNORECASE,
)
_MONEY = re.compile(r"\b(?:currency|money|valuta|pengar|kronor|kr)\b\.?", re.IGNORECASE)
_NO_RATE = (
    "There is no exchange rate, so do not say if an amount in one currency covers one in another"
)
_IMPOSSIBLE = re.compile(r"\b(?:impossible|omöjlig\w*)\b", re.IGNORECASE)
_VERDICT = re.compile(
    r"\b(?:(?:im|un)?possible|(?:un)?realistic|(?:in|un)?feasible|(?:o)?möjligt?|(?:o)?realistiskt?"
    r"|(?:o)?genomförbart?)\b",
    re.IGNORECASE,
)


def claims(answer, words: re.Pattern) -> list[str]:
    """Only code decides the verdict, so the texts must not state one of their own."""
    found = {m[0].lower() for text in _texts(answer) for m in words.finditer(text)}
    return [f'Do not write "{word}". Say what limits the goal.' for word in sorted(found)]


def about_all_of_them(question: str, unit: str) -> bool:
    """ "What is the market price of your shares?" is about all of them, also with the unit "SEK per share"."""
    one = unit.partition(" per ")[2]
    if not re.fullmatch(r"\w+", one):
        return False
    several = re.search(
        rf"\b(?:your|dina|era) (?:\w+ ){{0,3}}{re.escape(one)}(?:e?s|e?r|ar|or|(?:er|ar|or)na)\b",
        question, re.IGNORECASE,
    )  # fmt: skip
    each = re.search(
        r"\b(?:per|each|every|one|single|apiece|a piece|varje|styck\w*|ena?|var och en)\b", question, re.IGNORECASE,
    )  # fmt: skip
    return bool(several and not each)


def same_question(a: str, b: str) -> bool:
    """Most words are the same, so only the wording has changed."""
    one, other = (set(re.findall(r"\w+", text.lower())) for text in (a, b))
    return len(one & other) >= 0.6 * len(one | other)


def as_listed(text: str, options: list[str]) -> str:
    """The model shortens and rewords, so the listed option with the most of its words is meant, if
    there is only one."""

    def plain(option: str) -> str:
        return " ".join(option.split()).casefold().rstrip(".")

    def words(option: str) -> set[str]:
        return set(re.findall(r"\w+", option.lower()))

    if exact := next((o for o in options if plain(o) == plain(text)), None):
        return exact
    shared = [(len(words(text) & words(o)), o) for o in options]
    most = max(shared)[0]
    meant = [o for n, o in shared if n == most and n >= len(words(text)) / 2]
    return meant[0] if len(meant) == 1 else text


def _shown_in(rates: list[BaseRate]) -> set[float]:
    """The numbers of published rates, as they are written to the model."""
    return numbers_in(prompts.rates_text(rates))


@dataclass
class Draft:
    """A plan while it is made."""

    outline: Outline | None
    generated: GeneratedPlan
    steps: list[Step]
    critique: Critique | None = None
    sizes: list[RiskSize] = field(default_factory=list)
    lessons: dict[int, Lesson] = field(default_factory=dict)  # by the number of the risk

    @property
    def name(self) -> str:
        return self.outline.title if self.outline else self.generated.title

    def words(self) -> tuple[str, str]:
        """The main idea, and what is done in the steps."""
        plan = self.generated
        return f"{self.name}. {plan.approach}", " ".join(step.action for step in plan.steps)


# The names of columns, groups and facts are checked against lists instead.
NOT_TEXTS = {"series": "", "only": [], "aim": None, "so_far": None, "unit": ""}

# Words that say nothing about what the goal is.
_SMALL_WORDS = {
    "about", "actually", "after", "also", "before", "could", "every", "from", "have", "just",
    "like", "need", "really", "should", "some", "that", "the", "their", "them", "then", "this",
    "today", "tomorrow", "very", "want", "well", "will", "with", "within", "without", "would",
    "enough", "next", "year", "years", "month", "months", "week", "weeks", "day", "days", "half",
    "and", "for", "can", "get", "how", "into", "more", "than", "until", "when", "alla", "att",
    "bara", "det", "den", "dessa", "efter", "eller", "ett", "från", "för", "gärna", "göra",
    "halvår", "halvt", "han", "hon", "hur", "igen", "innan", "inom", "jag", "kan", "ska",
    "skulle", "kunna", "lite", "med", "mer", "min", "mina", "mitt", "måste", "måndag", "månad",
    "månader", "några", "nästa", "när", "och", "också", "om", "sedan", "sig", "som", "till",
    "under", "utan", "vara", "vecka", "veckor", "verkligen", "vill", "året", "åren",
}  # fmt: skip
_WISH = re.compile(
    r"^(?:(?:i|we)(?:'d| would)? (?:want|like|need|wish|plan) to|(?:jag|vi) (?:vill|skulle vilja|ska|behöver))\s+",
    re.IGNORECASE,
)
# Someone who argues for the goal. That must not reach the step that judges it.
_TALK = re.compile(r"[!?%]|[.;:]\s|\b(?:i|i'm|me|we|us|you|jag|mig|vi|oss|du|dig)\b", re.IGNORECASE)


def is_date_part(number: GoalNumber) -> bool:
    """2027 in "on 2027-01-06" is no amount. The model sometimes gives it as one."""
    unit = number.unit.strip()
    if unit and not _DATE_UNIT.search(unit):
        return False
    if unit and 1900 <= number.value <= 2100:
        return True
    dates = " ".join(_DATE_TEXT.findall(number.quote))
    return number.value in {float(n) for n in re.findall(r"\d+", dates)}


def own_words(text: str, parsed: ParsedGoal) -> str | None:
    """The goal as the user wrote it, if the model lost something the user named, such as the guitar in
    "learn guitar well enough to play five songs". Only for a short goal that is nothing but a goal."""
    text = _WISH.sub("", " ".join(text.split()))
    if len(text) > 160 or _TALK.search(text):
        return None
    words = {w for w in re.findall(r"[^\W\d_]{3,}", text.lower()) if w not in _SMALL_WORDS}
    written = [
        parsed.target,
        *parsed.success,
        *parsed.constraints,
        *(n.label for n in parsed.numbers),
    ]
    kept = " ".join(written).lower()
    gone = {w for w in words if w[:4] not in kept and w[:3] not in kept.split()}
    # When most of it is gone, the description is in another language.
    if not gone or len(gone) > len(words) / 2:
        return None
    return text[0].upper() + text[1:]


class Pipeline:
    def __init__(
        self,
        runtime: Runtime,
        language: str,
        today: date,
        cancelled: threading.Event,
        progress: Callable[..., None],
        *,
        online: bool = False,
        past: Past | None = None,
    ):
        """`progress` gets the step, and which plan of how many if there are several. `online` says that
        things can be looked up on the web after the questions. `past` is how earlier goals went."""
        self.runtime = runtime
        self.language = language
        self.today = today
        self._cancelled = cancelled
        self._progress = progress
        self._online = online
        self.past = past or Past()
        # What could not be looked up, so that the plan does not take it for known.
        self.not_found: list[str] = []
        # Where the user's own numbers are heading, for the plan.
        self.forecasts: list[Forecast] = []

    def _situation(
        self, understanding: Understanding, facts: list[Fact], *, forecasts: bool = True
    ) -> str:
        missing = rates_missing(understanding, facts)
        text = prompts.situation(understanding, facts, self.today, self.not_found, missing)
        shown = [f for f in self.forecasts if f.ahead and forecasts]
        return f"{text}\n{prompts.forecasts_text(shown)}" if shown else text

    def _ask(self, step: str, user: str, instructions: str, shape, stakes=(), facts=(), **options):
        """`facts` are written out where the model used their names, such as F2."""
        return ask(
            self.runtime,
            step,
            prompts.system(self.language, list(stakes), user),
            f"{user}\n\n{instructions}",
            shape,
            cancelled=self._cancelled,
            names={f.ref: self._written(f) for f in facts},
            **options,
        )

    @staticmethod
    def _written(fact: Fact) -> str:
        """What stands in a text instead of a name such as F2: the answer, if it is short."""
        about = fact.name or fact.label
        if fact.status == "known" and isinstance(fact.value, int | float):
            return f"{prompts.number_text(fact.value)} {fact.unit or ''}".strip()
        if fact.status == "known" and fact.value and len(str(fact.value)) <= 60:
            return f"“{about}: {fact.value}”" if fact.name else f"“{fact.value}”"
        return f"“{about}”"

    def _best_if(self, text: str) -> str:
        """The model sometimes starts a Swedish sentence with the English word."""
        return re.sub(r"^if\b", "om", text, flags=re.IGNORECASE) if self.language == "sv" else text

    # Understand

    def understand(self, text: str) -> tuple[ParsedGoal, Understanding, list[Fact]]:
        self._progress("parse_goal")
        # Half a year is also 6 months.
        times = periods_in(text)
        in_goal = numbers_in(text) | {p.amount for p in times}
        # And a year and a half is 1.5 years.
        in_goal |= {p.amount / 12 for p in times if p.unit == "months" and p.amount % 6 == 0}

        def passed(parsed: ParsedGoal) -> date | None:
            """A deadline before today, unless the user wrote that year."""
            try:
                day = deadline_date(parsed.deadline, self.today)
            except (ValueError, OverflowError):
                return None
            return day if day and day < self.today and str(day.year) not in text else None

        def no_deadline(parsed: ParsedGoal) -> bool:
            """What it wrote is no time, or one that the user did not give."""
            given = parsed.deadline
            try:
                day = deadline_date(given, self.today)
            except (ValueError, OverflowError):
                return True
            invented_time = given.kind == "from_now" and given.amount not in in_goal | {1}
            return given.kind != "none" and (not day or invented_time)

        def move_on(parsed: ParsedGoal) -> None:
            """The same day the next time it comes. The user sees the date and can change it."""
            if no_deadline(parsed):
                parsed.deadline = Deadline(kind="none", date=None, amount=None, unit=None)
            if day := passed(parsed):
                years = self.today.year - day.year or 1
                again = Deadline(kind="from_now", date=None, amount=years, unit="years")
                if deadline_date(again, day) < self.today:
                    again.amount = years + 1
                parsed.deadline.date = deadline_date(again, day).isoformat()

        def check(parsed: ParsedGoal) -> list[str]:
            problems = []
            try:
                deadline_date(parsed.deadline, self.today)
            except (ValueError, OverflowError):
                problems.append("deadline.date must be a real date as YYYY-MM-DD")
            if day := passed(parsed):
                problems.append(
                    f"deadline.date {day} has passed. Today is {self.today}. Write the next one"
                )
            if parsed.deadline.kind == "date" and not parsed.deadline.date:
                problems.append("deadline.date is missing")
            if parsed.deadline.kind == "from_now":
                if not parsed.deadline.amount or not parsed.deadline.unit:
                    problems.append("deadline.amount and deadline.unit are missing")
                elif parsed.deadline.amount not in in_goal | {1}:
                    problems.append("deadline.amount is not in the goal")
            for number in parsed.numbers:
                quote = " ".join(number.quote.split()).lower()
                if not quote or quote not in " ".join(text.split()).lower():
                    problems.append(f'The quote "{number.quote}" is not in the goal word for word')
                elif number.value not in numbers_in(number.quote) and not (
                    is_calendar(number.unit) and number.value in in_goal
                ):
                    problems.append(f'{number.value:g} is not the number in "{number.quote}"')
            allowed = in_goal | {self.today.year}
            if day := parsed.deadline.date:
                allowed |= numbers_in(day.replace("-", " "))
            if len(parsed.options) == 1:
                problems.append("options must list everything to choose between, or be empty")
            if not parsed.options and not parsed.success:
                problems.append("success is empty")
            described = [
                parsed.target,
                *parsed.success,
                *parsed.constraints,
                *parsed.options,
                *parsed.matters,
            ]
            return problems + invented(described, allowed)

        parsed = self._ask(
            "parse_goal",
            prompts.goal(text, self.today),
            prompts.PARSE_GOAL,
            ParsedGoal,
            check=check,
            without=move_on,
        )
        if parsed.harm != "none":
            # One word in a long answer is easily wrong, and declining is a serious step.
            review = self._ask(
                "parse_goal", prompts.goal(text, self.today), prompts.REVIEW_HARM, HarmReview
            )
            parsed.harm = review.harm
        elif parsed.options:
            parsed.options = self._split(text, list(dict.fromkeys(parsed.options)), parsed.matters)
        if parsed.harm == "none" and not parsed.options:
            self._keep_time(text, parsed)
            parsed.target = own_words(text, parsed) or parsed.target
            if day := next_month_like(text, deadline_date(parsed.deadline, self.today), self.today):
                parsed.deadline = Deadline(
                    kind="date", date=day.isoformat(), amount=None, unit=None
                )
            if parsed.deadline.kind == "date" and (age := unknown_birthday(text)):
                # The model has guessed how old the user is.
                parsed.deadline = Deadline(kind="none", date=None, amount=None, unit=None)
                if age.lower() not in " ".join([parsed.target, *parsed.constraints]).lower():
                    parsed.constraints = [*parsed.constraints, age[0].upper() + age[1:]]
            if day := next_season(text, deadline_date(parsed.deadline, self.today), self.today):
                parsed.deadline = Deadline(
                    kind="date", date=day.isoformat(), amount=None, unit=None
                )
        understanding = Understanding(
            target=parsed.target,
            # That a choice has been made says nothing about how to make it.
            success=[] if parsed.options else parsed.success,
            constraints=parsed.constraints,
            options=parsed.options,
            matters=parsed.matters if parsed.options else [],
            deadline=deadline_date(parsed.deadline, self.today),
            # Without any sign of money in the goal the model guesses, often dollars.
            currency=parsed.currency if _CURRENCY.search(text) else None,
            stakes=sorted(set(parsed.stakes)),
            reader=READER,
        )
        left = (understanding.deadline - self.today).days if understanding.deadline else None
        facts = [
            Fact(
                number=n,
                source="goal",
                status="known",
                label=found.label,
                input="number",
                unit=found.unit,
                role=found.role,
                value=found.value,
            )
            for n, found in enumerate(self._wanted(parsed, left), 1)
        ]
        return parsed, understanding, facts

    @staticmethod
    def _keep_time(text: str, parsed: ParsedGoal) -> None:
        """A time that the model wrote as a limit, or took for a whole year instead of half of one."""
        given = time_given(text, parsed.constraints)
        deadline = parsed.deadline
        a_year = (deadline.kind, deadline.amount, deadline.unit) == ("from_now", 1, "years")
        half_a_year = given and (given.amount, given.unit) == (6, "months")
        if given and (deadline.kind == "none" or (a_year and half_a_year)):
            parsed.deadline = Deadline(
                kind="from_now", date=None, amount=given.amount, unit=given.unit
            )
            # The deadline says it now.
            parsed.constraints = [
                c for c in parsed.constraints if c.strip(" .").lower() != given.text.lower()
            ]

    def _split(self, text: str, options: list[str], matters: list[str]) -> list[str]:
        """Keeping a sealed thing and opening it have different results, so they are two options."""
        if len(options) > 3:
            return options

        try:
            answer = self._ask(
                "parse_goal",
                prompts.options_text(text, options, matters),
                prompts.SPLIT_OPTIONS,
                SplitOptions,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return options
        found = list(dict.fromkeys(answer.options))
        kept = [o for o in options if o in found]
        # One option became two, and the others are as they were. Anything else is a new idea of the
        # model's, not something that was hidden in the user's words.
        split = len(found) == len(options) + 1 and len(kept) == len(options) - 1
        return found if split and not invented(found, numbers_in(text)) else options

    def reread(self, text: str, understanding: Understanding) -> Understanding:
        """For a goal from before choices were a kind of goal. What the user has corrected stays."""
        parsed, new, _ = self.understand(text)
        if parsed.harm != "none" or not new.options:
            return understanding.model_copy(update={"reader": READER})
        if understanding.options:
            # The user may have written these, so they only change if more was found in the goal.
            options = self._split(text, understanding.options, understanding.matters)
            return understanding.model_copy(update={"options": options, "reader": READER})
        # There was no place for what matters, so it was written among the limits.
        limits = [c for c in understanding.constraints if numbers_in(c)]
        wishes = [c for c in understanding.constraints if not numbers_in(c)]
        return understanding.model_copy(
            update={
                "options": new.options,
                "matters": list(dict.fromkeys([*wishes, *new.matters]))[:10],
                "constraints": limits,
                "success": [],
                "reader": READER,
            }
        )

    @staticmethod
    def _wanted(parsed: ParsedGoal, left: int | None) -> list[GoalNumber]:
        """Leaves out the deadline, which is stored on its own."""
        deadline, day = parsed.deadline, []
        if deadline.kind == "date" and deadline.date:
            parts = date.fromisoformat(deadline.date)
            day = [parts.day, parts.year]
        return [
            n
            for n in parsed.numbers
            if not (
                is_calendar(n.unit)
                and left is not None
                # "3 months" and the date it leads to can differ by some days.
                and abs(amount(n.value, n.unit).value - left) <= max(3, left * 0.05)
            )
            and not (n.value in day and n.unit.strip()[:3].lower() in _MONTHS)
            and not is_date_part(n)
        ]

    # Earlier goals

    def similar(self, understanding: Understanding, earlier: list[Understanding]) -> list[int]:
        """The places of the earlier goals that are like this one. How they went is not shown, so that it
        cannot decide which ones count."""
        self._progress("recall")

        every = {*range(1, len(earlier) + 1)}

        def check(answer: SimilarGoals) -> list[str]:
            seen = [g.number for g in answer.earlier]
            problems = [f"There is no earlier goal {n}" for n in sorted({*seen} - every)]
            problems += [f"Earlier goal {n} is missing" for n in sorted(every - {*seen})]
            return problems + [
                f"Earlier goal {n} is there twice" for n in every if seen.count(n) > 1
            ]

        try:
            answer = self._ask(
                "recall",
                prompts.earlier_goals(understanding, earlier),
                prompts.PICK_SIMILAR,
                SimilarGoals,
                wording=check,  # after the last try, what it did answer is used
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return []
        return sorted({g.number - 1 for g in answer.earlier if g.alike and g.number in every})

    # Interview

    def search(self, understanding: Understanding) -> Search:
        """Looks for facts in the user's files."""
        self._progress("read_files")
        return Search(self._ask, understanding, self.today, self.language)

    def questions(
        self,
        understanding: Understanding,
        facts: list[Fact],
        files: Iterable[str] = (),
        goal: str = "",
    ) -> list[Fact]:
        """`files` are the names of files that have been read already. `goal` is what the user wrote, because
        the description of it leaves out words."""
        self._progress("find_gaps")
        asked = [f for f in facts if f.source == "answer"]
        limit = min(QUESTIONS_PER_ROUND, QUESTIONS_MAX - len(asked))
        if limit <= 0:
            return []

        answered = {f.ref for f in facts if f.status in ("known", "unknown")}
        history = {f.ref for f in facts if is_history(f)}

        def asked_before(question: Question) -> bool:
            return any(same_question(question.question, f.label) for f in facts)

        def repeated(question: Question) -> bool:
            known = question.known_from in answered
            if question.known_from in history and asks_what_is_possible(question.question):
                known = False  # how it has been does not say what the user can do
            if understanding.options and any(
                again(question.question, facts)
                for again in (asks_loss_again, asks_worth_used_again, asks_profit_known)
            ):
                return True
            if (
                understanding.options
                and about_money(question.input, question.unit)
                and asks_loss_known(question.question, facts)
            ):
                return True
            return known or asked_before(question)

        first = []
        if understanding.options and not understanding.matters and not asked:
            question, name, why = prompts.WHAT_MATTERS[self.language]
            limit -= 1
            first = [
                Question(
                    question=question, known_from=None, name=name, why=why, impact="high", input="text", options=[], unit=None,
                    role="other",
                )
            ]  # fmt: skip
        currency = understanding.currency or "EUR"
        sells = [bool(prompts.SELLING.search(o)) for o in understanding.options]
        together = prompts.ALL_TOGETHER[self.language]

        def problem(q: Question) -> str | None:
            if q.input == "number" and ":" in (q.unit or ""):
                q.input = "text"  # a time such as 3:45 is not one number
            if q.input == "number" and q.unit:
                # The model often writes the word instead of which currency it is.
                q.unit = _MONEY.sub(currency, q.unit).strip()
                if (
                    any(sells)
                    and not all(sells)
                    and not together[0] in q.question
                    and about_all_of_them(q.question, q.unit)
                ):
                    # Nobody asks how many there are, so the value of one would say nothing.
                    q.unit = q.unit.partition(" per ")[0]
                    q.question = f"{q.question.rstrip(' ?')}{together[0]}?"
                    q.name = f"{q.name} {together[1]}"
                # Or dollars, because the text is in English. Only the user brings in a currency.
                for other in foreign(q.unit, understanding, facts, currency):
                    q.unit = re.sub(re.escape(other), currency, q.unit)
            if q.input == "choice" and not 2 <= len(set(q.options)) <= 6:
                return f'"{q.question}" needs 2 to 6 different options'
            if q.input == "number" and not q.unit:
                return f'"{q.question}" needs a unit, such as {currency} or hours per week'
            return None

        def about_money(input_type: str, unit: str | None) -> bool:
            return input_type == "number" and currency.lower() in (unit or "").lower()

        # Prices alone do not say what someone should do, and the model often stops at them.
        only_amounts = bool(understanding.options and asked) and all(
            about_money(f.input, f.unit) or f.label == prompts.WHAT_MATTERS[self.language][0]
            for f in asked
        )

        # What decides a choice and is easily forgotten: what says that it has been asked, and the reminder.
        texts = [*understanding.constraints, *(f.label for f in facts)]
        forgotten: list[tuple[Callable[[str], object], str]] = []
        repair = any(prompts.REPAIR.search(o) for o in understanding.options)
        if repair and not any(prompts.AGE.search(t) for t in (understanding.target, *texts)):
            forgotten.append((prompts.AGE.search, prompts.ASK_AGE))
        if (
            any(prompts.USING.search(o) for o in understanding.options)
            and any(
                prompts.WORTH_LESS.search(t)
                for t in (
                    understanding.target,
                    *understanding.options,
                    *understanding.matters,
                    *texts,
                )
            )
            # Earlier it took the place of what was paid, and a limit says nothing about an unknown loss.
            and loss_is_known(facts)
            and not any(asks_loss_limit(t) for t in texts)
        ):
            forgotten.append((asks_loss_limit, prompts.ASK_LOSS))

        def left_out(answer: Questions) -> list[str]:
            """Only asked once, because the model can know better."""
            missing = [
                reminder
                for about, reminder in forgotten
                if not any(about(q.question) for q in answer.questions)
            ]
            forgotten.clear()
            return missing

        def check(answer: Questions) -> list[str]:
            return [text for q in answer.questions if (text := problem(q))]

        def ends_too_early(answer: Questions) -> list[str]:
            """Worth another try, but if the model has nothing more to ask, that is fine."""
            new = [q for q in answer.questions if not repeated(q)]
            if only_amounts and all(about_money(q.input, q.unit) for q in new):
                return [prompts.ONLY_AMOUNTS]
            return [prompts.ONLY_REPEATED] if answer.questions and not new else []

        def drop_wrong(answer: Questions) -> None:
            """One bad question must not cost the user the good ones."""
            answer.questions = [q for q in answer.questions if not problem(q) and not repeated(q)]

        user = (
            prompts.situation(understanding, facts, self.today)
            + "\n<earlier_questions>\n"
            + ("\n".join(f"- {f.ref} {f.label}" for f in asked) or "- none")
            + "\n</earlier_questions>\n<files_already_read>\n"
            + ("\n".join(f"- {name}" for name in files) or "- none")
            + "\n</files_already_read>"
        )
        lessons = self.past.lessons()
        if lessons:
            user += "\n" + prompts.lessons_text(lessons)
        answer = self._ask(
            "find_gaps",
            user,
            prompts.NEXT_QUESTIONS.format(
                limit=limit,
                currency=currency,
                online=prompts.FOUND_ONLINE_LATER if self._online else "",
            )
            + (
                prompts.CHOOSE_QUESTIONS.format(language=prompts.LANGUAGES[self.language])
                if understanding.options
                else ""
            )
            + (prompts.ASK_FROM_LESSONS if lessons else ""),
            Questions,
            understanding.stakes,
            facts,
            check=check,
            wording=lambda answer: ends_too_early(answer) + left_out(answer),
            without=drop_wrong,
        )
        rank = {"high": 0, "medium": 1, "low": 2}
        # A question with little influence on the plan is not worth the user's time.
        useful = sorted(
            (q for q in answer.questions if q.impact != "low" and not repeated(q)),
            key=lambda q: rank[q.impact],
        )
        said = [goal, understanding.target, *understanding.matters, *texts]
        said += [f.value for f in facts if isinstance(f.value, str)]
        # Between two ways to sell, what was paid is the same.
        if (
            any(sells)
            and not all(sells)
            and not any(prompts.never_bought(t) for t in said)
            and not any(
                prompts.PAID.search(t) for t in (*said, *(q.question for q in useful[:limit]))
            )
        ):
            question, name, why = prompts.WHAT_WAS_PAID[self.language]
            limit = max(1, limit - 1)
            first.append(
                Question(
                    question=question, known_from=None, name=name, why=why, impact="high", input="number", options=[], unit=currency,
                    role="other",
                )
            )  # fmt: skip
        start = max((f.number for f in facts), default=0) + 1
        return [
            Fact(
                number=n,
                source="answer",
                status="asked",
                label=q.question,
                name=q.name,
                why=q.why,
                impact=q.impact,
                input=q.input,
                options=list(dict.fromkeys(q.options)) if q.input == "choice" else [],
                unit=with_period(q.unit, q.question) if q.input == "number" else None,
                role=self._role(q),
            )
            for n, q in enumerate(first + useful[:limit], start)
        ]

    @staticmethod
    def _role(question: Question) -> Role:
        """A limit on spending must be a total amount of money, not a rate."""
        if question.input != "number" or question.role != "spending_limit":
            return "other"
        if not asks_for_limit(question.question):
            return "other"  # what a repair costs is no limit for what the user can pay
        unit = amount(1, with_period(question.unit, question.question))
        return "spending_limit" if "days" not in unit.dimensions else "other"

    # Online

    def searches(
        self,
        understanding: Understanding,
        facts: list[Fact],
        earlier: Iterable[str],
        files: Iterable[str],
    ) -> list[WebSearch]:
        """What to search for on the web. Queries with private details never leave this function."""
        self._progress("choose_searches")
        earlier, files = list(earlier), list(files)

        def problems(query: str) -> list[str]:
            found = private_details(query, facts, self.today.year, files)
            if any(same_question(query, e) for e in earlier):
                found.append("One of the queries has been searched for already")
            return found

        def check(answer: Searches) -> list[str]:
            return [p for s in answer.searches for p in problems(s.query)]

        def drop_wrong(answer: Searches) -> None:
            answer.searches = [s for s in answer.searches if not problems(s.query)]

        user = (
            prompts.situation(understanding, facts, self.today)
            + "\n<searched_already>\n"
            + ("\n".join(f"- {query}" for query in earlier) or "- none")
            + "\n</searched_already>"
        )
        try:
            answer = self._ask(
                "choose_searches",
                user,
                prompts.CHOOSE_SEARCHES.format(limit=SEARCHES_MAX),
                Searches,
                check=check,
                without=drop_wrong,
            )
            chosen = list({s.query.casefold(): s for s in answer.searches}.values())[:SEARCHES_MAX]
            if not chosen:
                return []
            # Asked separately and without the situation. A name can only be recognised by reading.
            review = self._ask(
                "choose_searches",
                "<queries>\n"
                + "\n".join(f"{n}. {s.query}" for n, s in enumerate(chosen, 1))
                + "\n</queries>",
                prompts.REVIEW_QUERIES,
                QueryReview,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return []  # the plan can be made without
        # A query that the answer leaves out has not been cleared.
        fine = {q.number for q in review.queries if not q.private}
        fine -= {q.number for q in review.queries if q.private}
        return [s for n, s in enumerate(chosen, 1) if n in fine]

    def sources(
        self, understanding: Understanding, facts: list[Fact], offered: list[Option]
    ) -> list[dict]:
        """Which of the offered sources would help. Without any, the model is not asked."""
        sure = [o.lookup for o in offered if o.sure]
        offered = [o for o in offered if not o.sure]
        if not offered:
            return sure
        self._progress("choose_searches")
        known = {o.ref: o for o in offered}
        told = [understanding.target, *understanding.success, *understanding.constraints]
        told += [*understanding.options, *understanding.matters]
        told += [f"{f.label} {f.value or ''}" for f in facts if f.source in ("goal", "answer")]
        said = " ".join(" ".join(told).split()).casefold()

        def problem(picked: PickedSource) -> str | None:
            if picked.source not in known:
                return f"{picked.source} is not in the list"
            option, place = known[picked.source], " ".join((picked.place or "").split())
            kind = option.lookup["kind"]
            if kind not in ("weather", "statistic"):
                return None
            unnamed = place.casefold() in ("", "null", "none")
            if kind == "statistic":
                where = countries_in(picked.country or "")
                if unnamed:
                    # Without a place it is about the user's own country, or the one that code found.
                    if where - {option.lookup["country"]}:
                        return (
                            "Copy the place that is in that country from the goal, or leave it out"
                        )
                    return None
                if place.casefold() not in said:
                    return f'"{place}" is not in the goal or the facts. Copy it or write null'
                if len(where) != 1:
                    return f'Write the country that "{place}" is in, or leave the source out'
                (country,) = where
                if not option.home and country != option.lookup["country"]:
                    return "The figure is for another country. Leave it out"
                if not in_country(option, country, self.language):
                    return "There is no figure for that country. Leave it out"
                return None
            if unnamed:
                return "The weather needs a place. Leave it out if none is named"
            if place.casefold() not in said:
                return f'"{place}" is not in the goal or the facts. Copy it exactly or leave it out'
            if (
                len(place) > 60
                or private_details(place, facts, self.today.year)
                or re.search(r"\d", place)
            ):
                return "Name only the town or area, without numbers or names of people"
            return None

        def check(answer: PickedSources) -> list[str]:
            return [text for s in answer.sources if (text := problem(s))]

        def drop_wrong(answer: PickedSources) -> None:
            answer.sources = [s for s in answer.sources if not problem(s)]

        try:
            answer = self._ask(
                "choose_searches",
                f"{prompts.situation(understanding, facts, self.today)}\n{prompts.sources_text(offered)}",
                prompts.CHOOSE_SOURCES,
                PickedSources,
                check=check,
                without=drop_wrong,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return sure
        chosen = {}
        for picked in answer.sources:
            option, more = known[picked.source], {"reason": picked.reason}
            if option.lookup["kind"] == "statistic" and (
                where := countries_in(picked.country or "")
            ):
                option = in_country(option, where.pop(), self.language) or option
            if option.lookup["kind"] == "weather":
                place = " ".join(picked.place.split())
                until = self._day_in(picked.day, " ".join(told)) or understanding.deadline
                more |= {"place": place, "until": until, "language": self.language}
            chosen.setdefault(picked.source, option.lookup | more)
        return [*sure, *chosen.values()]

    def _day_in(self, day: str | None, text: str) -> date | None:
        """The day that the model found, if it is still to come and written in the text."""
        try:
            found = date.fromisoformat(day or "")
        except ValueError:
            return None
        return found if found >= self.today and written_out(found, text, numbers_in(text)) else None

    def pick_pages(self, query: str, reason: str | None, results: list[Result]) -> list[Result]:
        """The model only chooses numbers, so it cannot come up with an address of its own."""
        shown = results[:RESULTS_SHOWN]

        def check(answer: PickedPages) -> list[str]:
            wrong = any(not 1 <= n <= len(shown) for n in answer.pages)
            return [f"pages may only contain numbers from 1 to {len(shown)}"] if wrong else []

        def drop_wrong(answer: PickedPages) -> None:
            answer.pages = [n for n in answer.pages if 1 <= n <= len(shown)]

        try:
            answer = self._ask(
                "look_up",
                prompts.results_text(query, reason, shown),
                prompts.PICK_PAGES.format(limit=PAGES_PER_SEARCH),
                PickedPages,
                check=check,
                without=drop_wrong,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return []
        return [shown[n - 1] for n in dict.fromkeys(answer.pages)][:PAGES_PER_SEARCH]

    def read_page(
        self,
        understanding: Understanding,
        facts: list[Fact],
        page: Page,
        address: str,
        wanted: str | None,
        now: datetime,
    ) -> list[Fact]:
        search = Search(self._ask, understanding, self.today, self.language)
        return search.on_page(page, address, wanted, facts, now)

    # Plan

    def checks(self, understanding: Understanding, facts: list[Fact]) -> list[Check]:
        """Calculations on the user's own numbers. A broken one is reviewed separately, because
        it can make the goal impossible."""
        if understanding.options:
            return []  # there is no target to fall short of
        # A pace per week says nothing about the rest of today, so then there is no TIME_LEFT.
        left = (understanding.deadline - self.today).days if understanding.deadline else None
        values = numeric_values(facts, left)
        waiting = waiting_check(facts, time_left(understanding.deadline, self.today))
        always = [waiting] if waiting else []
        if len(values) < 2:
            return always
        self._progress("check_numbers")
        situation = self._situation(understanding, facts)
        names = ", ".join(values)
        # What a website says is not enough to call a goal impossible. A central bank's rate is.
        from_pages = {
            f.ref for f in facts if f.source == "web" and f.evidence and f.evidence.place != "rate"
        }
        history = {f.ref for f in facts if is_history(f)}
        results: list[Check] = []

        def uses(formula: str) -> set[str]:
            return {*re.findall(r"F\d+", formula)}

        def check(answer: ProposedChecks) -> list[str]:
            results.clear()
            problems = []
            for proposed in answer.checks:
                try:
                    results.append(run_check(proposed, values))
                except BadFormula as error:
                    problems.append(f'"{proposed.name}": {error}, or leave the check out')
            return problems

        user = f"{situation}\n<numbers>\n{names}\n</numbers>"
        try:
            self._ask("check_numbers", user, prompts.PROPOSE_CHECKS, ProposedChecks, check=check)
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            # Without a usable formula there is simply no check. The plan can still be made.
            return always

        # With the user's own number for what they can do, the average of earlier months decides nothing.
        own = [r for r in results if not uses(r.available_formula) & history]
        results = [
            r
            for r in results
            if r.met
            or not uses(r.available_formula) & history
            or not any(
                o.met and o.unit == r.unit and uses(o.needed_formula) & uses(r.needed_formula)
                for o in own
            )
        ]
        confirmed = []
        for result in results:
            if not result.met:
                review = self._ask(
                    "check_numbers",
                    f"{situation}\n<calculation>\n{prompts.check_text(result)}\n</calculation>",
                    prompts.REVIEW_CHECK,
                    CheckReview,
                )
                if not review.calculation_right:
                    continue
                around = (review.way_around or "").strip().lower()
                used = uses(result.needed_formula) | uses(result.available_formula)
                hard = around in ("", "null", "none") and not used & (from_pages | history)
                result = result.model_copy(update={"hard": hard})
            confirmed.append(result)
        if waiting and any(waiting.needed_formula in c.needed_formula for c in confirmed):
            return confirmed  # the model has compared it already
        return confirmed + always

    # Forecast

    def forecast(
        self,
        understanding: Understanding,
        facts: list[Fact],
        found: list[series.Series],
        models: Callable[[], dict[str, Method]],
        left_out: Collection[str] = (),
    ) -> list[Forecast]:
        """The model points at what the goal depends on, and code calculates where it is heading. This is a
        help, so without a usable answer the plan is made without it."""
        self._progress("forecast")
        try:
            goal = self._ask(
                "forecast", prompts.bare_goal(understanding), prompts.KIND_OF_GOAL, GoalKind
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return []
        if goal.kind == "result":
            return []
        by_ref = {s.ref: s for s in found}
        allowed = supported_numbers(understanding, facts, self.today)

        def wrong(picked: PickedSeries) -> list[str]:
            problems = series.problems(picked, by_ref, facts, left_out)
            return problems + invented(picked.model_copy(update=NOT_TEXTS), allowed)

        def measuring(answer: PickedForecasts) -> set[str]:
            return {series.ref_in(j.series) for j in answer.judged if j.link == "measures"}

        def check(answer: PickedForecasts) -> list[str]:
            for picked in answer.forecasts:
                series.tidy(picked, by_ref)
            helping = measuring(answer)
            return [p for picked in answer.forecasts for p in wrong(picked)] + [
                f'{p.series} is in forecasts, but its link is not "measures"'
                for p in answer.forecasts
                if p.series in by_ref and p.series not in helping
            ]

        reminded = False

        def no_aim(answer: PickedForecasts) -> list[str]:
            """Only asked once, because there can be a reason."""
            nonlocal reminded
            if reminded:
                return []
            found = [p for f in answer.forecasts for p in series.forgotten_aim(f, by_ref, facts)]
            reminded = bool(found)
            return found

        def drop_wrong(answer: PickedForecasts) -> None:
            helping = measuring(answer)
            for picked in answer.forecasts:
                series.tidy(picked, by_ref)
                if wrong(picked):
                    # Without something to compare with, the forecast itself can still be right.
                    picked.aim = picked.direction = picked.so_far = None
            answer.forecasts = [p for p in answer.forecasts if p.series in helping and not wrong(p)]

        try:
            answer = self._ask(
                "forecast",
                self._situation(understanding, facts) + "\n" + prompts.series_text(found),
                prompts.PICK_FORECASTS,
                PickedForecasts,
                understanding.stakes,
                facts,
                check=check,
                wording=no_aim,
                without=drop_wrong,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return []
        if not answer.forecasts:
            return []
        made, tested = [], models()
        for picked in answer.forecasts[:FORECASTS_MAX]:
            if self._cancelled.is_set():
                raise Cancelled
            one = by_ref[picked.series]
            try:
                result = series.forecast(picked, one, understanding, facts, self.today, tested)
            except BadQuery as error:
                log.info("a series could not be read: %s", type(error).__name__)
                continue
            if result and result not in made:
                made.append(result)
        return made

    def early_verdict(self, understanding: Understanding, checks: list[Check]) -> Verdict | None:
        return blocker(understanding, checks, self.today)

    def plan(self, understanding: Understanding, facts: list[Fact], checks: list[Check]) -> Plan:
        situation = self._situation(understanding, facts) + "\n" + prompts.checks_text(checks)
        allowed, coming = supported_numbers(understanding, facts, self.today), set()
        for c in checks:
            for value in (c.needed, c.available):
                allowed |= {value, round(value), float(prompts.number_text(value))}
        if shown := [f for f in self.forecasts if f.ahead]:
            ends = {float(prompts.number_text(x)) for f in shown for x in _ends(f)}
            # A small whole number stands for many other things in a plan.
            coming = {x for x in ends - allowed if x > 10 or x % 1}
            allowed |= numbers_in(prompts.forecasts_text(shown))

        left = time_left(understanding.deadline, self.today)
        # The verdict is about the plan. A forecast is about doing nothing, so the judge does not see it.
        without_forecast = "\n".join(
            (self._situation(understanding, facts, forecasts=False), prompts.checks_text(checks))
        )
        options, amounts, comparisons, weighing, carry_out = [], [], [], None, ""
        if understanding.options:
            amounts, comparisons = self._amounts(understanding, facts, situation)
            situation += "\n" + prompts.amounts_text(amounts)
            situation += "\n" + prompts.comparisons_text(comparisons, facts)
            shown = [a.value for a in amounts]
            shown += [v for c in comparisons for v in (c.value, abs(c.value - c.wanted))]
            for value in shown:
                allowed |= {value, round(value), float(prompts.number_text(value))}
            weighing = self._weigh(understanding, facts, situation, allowed, amounts, comparisons)
            options = weighing.options
            situation += "\n" + prompts.choice_text(weighing)
            chosen = weighing.choice in understanding.options
            carry_out = prompts.PLAN_CHOICE if chosen else prompts.PLAN_UNDECIDED

        def meaning(answer: Answer) -> list[str]:
            """A gain that is called a loss, or a target that is not reached after all. Also amounts in
            two currencies that are compared without a rate."""
            if any(compares_without_rate(t, understanding, facts) for t in _texts(answer)):
                return [_NO_RATE]
            if late := wrong_in(answer, left) + as_effect(answer, coming):
                return late
            if not weighing:
                return []
            about = (amounts, comparisons, facts)
            return list(dict.fromkeys(p for t in _texts(answer) for p in misnamed(t, *about)))

        outlines, do_nothing = self._outline(understanding, facts, situation, allowed)
        drafts = self._each(
            "generate_plan",
            outlines,
            lambda outline: self._generate(
                understanding, facts, situation, allowed, outline, carry_out, meaning, coming
            ),
        )

        def challenge(draft: Draft) -> Draft:
            draft.critique = self._critique(
                understanding, facts, situation, allowed, draft, meaning,
                lambda t: (
                    wrong_times(t, left)
                    + (misnamed(t, amounts, comparisons, facts) if weighing else [])
                ),
            )  # fmt: skip
            if (deadline := understanding.deadline) and plenty_of_time(
                draft.steps, time_left(deadline, self.today)
            ):
                draft.critique.risks = [
                    r
                    for r in draft.critique.risks
                    if not only_repeats_deadline(r, deadline, self.today)
                ]
            self._remember(understanding, facts, situation, allowed, draft)
            return draft

        drafts = self._each("critique_plan", drafts, challenge)
        self._progress("estimate")
        for draft in drafts:
            draft.sizes = self._size_risks(understanding, situation, draft)
        rates, of_risks = self._match_rates(understanding, facts, allowed, drafts)

        budget = budget_of(facts)
        variants = self._variants(drafts, of_risks, understanding, budget)
        best, picked_for = pick(variants)
        chosen = variants[best]

        if weighing:
            verdict, urgent = recommend(weighing, understanding.options), weighing.urgent_safety
        else:
            verdict, urgent = self._judge(
                understanding, facts, checks, chosen, rates, without_forecast, allowed - coming,
                shortest(drafts[best].steps),
            )  # fmt: skip

        plan = Plan(
            **{name: getattr(chosen, name) for name in Variant.model_fields},
            verdict=verdict,
            summary=None,
            urgent_safety=(urgent or "").strip() or None,
            days_left=(understanding.deadline - self.today).days
            if understanding.deadline
            else None,
            budget=budget,
            checks=checks,
            options=options,
            amounts=amounts,
            comparisons=comparisons,
            others=[v for n, v in enumerate(variants) if n != best],
            picked_for=picked_for,
            do_nothing=do_nothing,
            rates=rates,
            own_rate=None if understanding.options else self.past.rate(),
            forecasts=self.forecasts,
            simulation=Simulation(runs=RUNS, seed=SEED),
            understanding=understanding,
            facts=facts,
        )
        plan.summary = self._explain(plan, drafts[best].critique, allowed, meaning, coming)
        return plan

    def _outline(
        self, understanding: Understanding, facts: list[Fact], situation: str, allowed: set[float]
    ) -> tuple[list[Outline | None], str | None]:
        """Different ways to reach the goal. A single one is planned as if nobody had asked, so it is
        None. For a choice, the options are the different ways already."""
        if understanding.options:
            return [None], None
        self._progress("outline_plans")

        def check(answer: Outlines) -> list[str]:
            if (answer.do_nothing or "").strip().lower() in ("", "null", "none"):
                answer.do_nothing = None
            problems = invented(answer, allowed)
            for n, plan in enumerate(answer.plans):
                if any(same_question(plan.approach, p.approach) for p in answer.plans[:n]):
                    problems.append(f'"{plan.title}" is the same way as an earlier one')
            return problems

        def drop_wrong(answer: Outlines) -> None:
            kept: list[Outline] = []
            for plan in answer.plans:
                alike = any(same_question(plan.approach, p.approach) for p in kept)
                if not alike and not invented(plan, allowed):
                    kept.append(plan)
            answer.plans = kept
            if answer.do_nothing and (
                unsupported(answer.do_nothing, allowed) or claims([answer.do_nothing], _VERDICT)
            ):
                answer.do_nothing = None

        try:
            answer = self._ask(
                "outline_plans",
                situation,
                prompts.OUTLINE_PLANS.format(language=prompts.LANGUAGES[self.language]),
                Outlines,
                understanding.stakes,
                facts,
                check=check,
                wording=lambda a: claims(a, _VERDICT),
                without=drop_wrong,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return [None], None  # one plan is better than none
        if answer.size == "errand":
            return [None], None
        nothing = None if answer.nothing_changes else answer.do_nothing
        if nothing and not adds_something(nothing, understanding):
            nothing = None
        ways = answer.plans if len(answer.plans) > 1 else [None]
        return [*ways], nothing

    def _each[T, R](self, step: str, items: list[T], work: Callable[[T], R]) -> list[R]:
        """Does the same for every plan. One that fails is left out, as long as there is another."""
        done, failed = [], None
        for n, item in enumerate(items, 1):
            self._progress(step, *((n, len(items)) if len(items) > 1 else ()))
            try:
                done.append(work(item))
            except ModelError as error:
                if error.code != "bad_answer":
                    raise
                failed = error
        if not done and failed:
            raise failed
        return done

    def _generate(
        self,
        understanding: Understanding,
        facts: list[Fact],
        situation: str,
        allowed: set[float],
        outline: Outline | None,
        carry_out: str,
        meaning: Callable[[Answer], list[str]],
        coming: set[float],
    ) -> Draft:
        currency = understanding.currency or "EUR"  # as in the questions

        def drop_references(answer: GeneratedPlan) -> None:
            """The size that the model chose is used when it points at something without a cost."""
            for n, step in enumerate(answer.steps, 1):
                step.after = [earlier for earlier in step.after if 1 <= earlier < n]
                alone = [step.model_copy(update={"after": []})]
                if self._plan_problems(
                    answer.model_copy(update={"steps": alone}), facts, allowed, currency
                ):
                    step.cost_fact = None

        def repeated(answer: GeneratedPlan) -> list[str]:
            """Twice can be meant, such as an appointment that comes back."""
            for n, step in enumerate(answer.steps, 1):
                same = [
                    m for m, s in enumerate(answer.steps, 1) if same_question(s.action, step.action)
                ]
                if len(same) > 2 and same[0] == n:
                    numbers = ", ".join(map(str, same))
                    return [
                        f"Steps {numbers} are the same. Write it once, with how long it goes on"
                    ]
            return []

        def forecast_as_target(answer: GeneratedPlan) -> list[str]:
            """Where it is heading by itself is nothing to do or to check off."""
            return [
                f"Step {n} has a number from <if_nothing_changes> in action or done_when. Use the user's own "
                "target there, or no number"
                for n, step in enumerate(answer.steps, 1)
                if numbers_in(f"{step.action}. {step.done_when}") & coming
            ]

        told: set[str] = set()

        def shorter_than_said(answer: GeneratedPlan) -> list[str]:
            """Only asked once for each period, because it can be about something else, such as a lease."""
            found = []
            for n, step in enumerate(answer.steps, 1):
                period = too_short(f"{step.action}. {step.done_when}", step.duration)
                if period and period not in told:
                    told.add(period)
                    found.append(
                        f'Step {n} says "{period}", but duration is "{step.duration}". Choose a size '
                        "that covers it, if that is how long the step goes on"
                    )
            return found

        payable = _payable(facts, currency)
        prices = [f.ref for f in facts if f.ref in payable and shop_price(f.label, f.evidence)]
        rule, reminded = "", False
        if prices:
            example = ", ".join(prices[:2]) if len(prices) > 1 else prices[0]
            rule = prompts.KNOWN_PRICES.format(names=", ".join(prices), example=example)

        def price_not_used(answer: GeneratedPlan) -> list[str]:
            """Only asked once, because the prices can be about something that this plan does not buy."""
            nonlocal reminded
            used = {ref for step in answer.steps for ref in cost_facts(step)}
            if reminded or not prices or used & {*prices}:
                return []
            reminded = True
            return [
                (
                    f"No step has {' or '.join(prices)} as cost_fact, although the price is known. If a step "
                    f'pays for that, write its name, or all names if none is chosen, such as "{example}"'
                )
            ]

        compared: set[int] = set()

        def dearer_offer(answer: GeneratedPlan) -> list[str]:
            """Only asked once for each step. The dearer one can be right, but then the user must know why."""
            found = []
            for n, step in enumerate(answer.steps, 1):
                offer = dearer(step.cost_fact, facts, payable)
                if offer and n not in compared:
                    compared.add(n)
                    found.append(
                        f"Step {n} pays {prompts.number_text(offer.price)} for {step.cost_fact}, but "
                        f"{offer.other_ref} is {prompts.number_text(offer.other_price)} for the same thing "
                        f"on {offer.other}. Choose the cheaper one, or say in reason what the dearer one "
                        "gives this user that is worth the difference"
                    )
            return found

        generated = self._ask(
            "generate_plan",
            f"{situation}\n{prompts.way_text(outline)}" if outline else situation,
            prompts.GENERATE_PLAN.format(
                currency=understanding.currency or "the user's currency",
                language=prompts.LANGUAGES[self.language],
            )
            + (prompts.PLAN_APPROACH if outline else "")
            + carry_out
            + rule,
            GeneratedPlan,
            understanding.stakes,
            facts,
            check=lambda answer: self._plan_problems(answer, facts, allowed, currency),
            wording=lambda answer: (
                meaning(answer)
                + forecast_as_target(answer)
                + shorter_than_said(answer)
                + repeated(answer)
                + price_not_used(answer)
                + dearer_offer(answer)
            ),
            without=drop_references,
            max_tokens=3500,
        )
        steps = steps_with_ranges(generated.steps, facts)
        for planned, step in zip(generated.steps, steps, strict=True):
            step.dearer = dearer(planned.cost_fact, facts, payable)
        return Draft(outline, generated, steps)

    def _critique(
        self,
        understanding: Understanding,
        facts: list[Fact],
        situation: str,
        allowed: set[float],
        draft: Draft,
        meaning: Callable[[Answer], list[str]],
        misnames: Callable[[str], list[str]],
    ) -> Critique:
        generated, steps = draft.generated, draft.steps
        plan_text = prompts.plan_text(generated.title, generated.approach, steps)
        usable = (
            allowed
            # Numbers of the plan's own suggestions may be discussed.
            | {n for text in _texts(generated) for n in numbers_in(text)}
            | set(range(1, len(steps) + 1))
        )

        def risk_problems(answer: Critique) -> list[str]:
            problems = [] if answer.risks else ["risks is empty"]
            problems += [
                f"There is no step {r.step}"
                for r in answer.risks
                if r.step is not None and not 1 <= r.step <= len(steps)
            ]
            return problems + invented(answer, usable)

        def drop_risks(answer: Critique) -> None:
            for part in ("risks", "side_effects", "hidden_assumptions"):
                kept = [
                    x
                    for x in getattr(answer, part)
                    if not invented(x, usable) and not any(misnames(t) for t in _texts(x))
                ]
                setattr(answer, part, kept)

        return self._ask(
            "critique_plan",
            f"{situation}\n{plan_text}",
            prompts.CRITIQUE_PLAN,
            Critique,
            understanding.stakes,
            facts,
            check=risk_problems,
            wording=lambda a: claims(a, _IMPOSSIBLE) + meaning(a),
            without=drop_risks,
            max_tokens=3500,
        )

    def _remember(
        self,
        understanding: Understanding,
        facts: list[Fact],
        situation: str,
        allowed: set[float],
        draft: Draft,
    ) -> None:
        """Looks at what surprised the user in similar goals. A question of its own, so that finding the
        risks works the same with and without a history."""
        lessons, risks = self.past.lessons(), draft.critique.risks
        if not lessons:
            return
        generated = draft.generated
        usable = (
            allowed
            | {n for text in _texts(generated) for n in numbers_in(text)}
            | {n for lesson in lessons for n in numbers_in(lesson.text)}
            | set(range(1, len(draft.steps) + 1))
        )

        def wrong(item) -> list[str]:
            if not 1 <= item.lesson <= len(lessons):
                return [f"There is no lesson {item.lesson}"]
            if not item.applies:
                return []
            if item.covered_by is not None:
                found = 1 <= item.covered_by <= len(risks)
                return [] if found else [f"There is no risk {item.covered_by}"]
            if not item.risk:
                return [f"Lesson {item.lesson}: write the risk, or say which risk covers it"]
            problems = invented(item.risk, usable)
            if item.risk.step is not None and not 1 <= item.risk.step <= len(draft.steps):
                problems.append(f"There is no step {item.risk.step}")
            return problems

        def drop_wrong(answer: LessonsHere) -> None:
            answer.lessons = [item for item in answer.lessons if not wrong(item)]

        plan_text = prompts.plan_text(generated.title, generated.approach, draft.steps)
        try:
            answer = self._ask(
                "critique_plan",
                f"{situation}\n{plan_text}\n{prompts.risks_text(risks)}\n"
                f"{prompts.lessons_text(lessons)}",
                prompts.USE_LESSONS,
                LessonsHere,
                understanding.stakes,
                facts,
                check=lambda a: [p for item in a.lessons for p in wrong(item)],
                wording=lambda a: claims(a, _IMPOSSIBLE),
                without=drop_wrong,
                max_tokens=2500,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return
        # Names only, so that a test run shows what the lessons did.
        log.debug("lessons: %s", [(i.lesson, i.applies, i.covered_by) for i in answer.lessons])
        new = 0
        for item in answer.lessons:
            lesson = lessons[item.lesson - 1]
            if not item.applies:
                continue
            if item.covered_by is not None:
                draft.lessons.setdefault(item.covered_by, lesson)
                continue
            alike = [
                n for n, r in enumerate(risks, 1)
                if same_question(r.description, item.risk.description)
            ]  # fmt: skip
            if alike:
                draft.lessons.setdefault(alike[0], lesson)
            elif new < NEW_RISKS_MAX:
                risks.append(item.risk)
                draft.lessons[len(risks)] = lesson
                new += 1

    def _size_risks(
        self, understanding: Understanding, situation: str, draft: Draft
    ) -> list[RiskSize]:
        """What the risks do to time and cost. Asked on its own, so that finding the risks is not mixed
        with measuring them."""
        risks = draft.critique.risks
        if not risks:
            return []

        def tidy(answer: RiskSizes) -> None:
            first = {s.risk: s for s in reversed(answer.sizes) if 1 <= s.risk <= len(risks)}
            for one in first.values():
                if one.same_cause_as is not None and not 1 <= one.same_cause_as < one.risk:
                    one.same_cause_as = None
            answer.sizes = [first[n] for n in sorted(first)]

        def check(answer: RiskSizes) -> list[str]:
            problems = []
            if sorted(s.risk for s in answer.sizes) != [*range(1, len(risks) + 1)]:
                problems.append(f"sizes must have the risks 1 to {len(risks)}, once each")
            problems += [
                f"Risk {s.risk}: same_cause_as must be an earlier risk or null"
                for s in answer.sizes
                if s.same_cause_as is not None and not 1 <= s.same_cause_as < s.risk
            ]
            return problems

        planned = sum(s.cost.typical for s in draft.steps)

        def too_dear(answer: RiskSizes) -> list[str]:
            """Accepted if the model keeps to it, because an accident can cost more than a cheap plan."""
            return [
                f"Risk {s.risk}: {s.cost} is far more than the whole plan costs, which is about "
                f"{prompts.number_text(round(planned))}. Choose only what the risk adds to that"
                for s in answer.sizes
                if s.effect in ("cost", "delay_and_cost")
                and 0 < planned * RISK_COST_MAX < size(*COSTS[s.cost]).typical
            ]

        generated = draft.generated
        plan_text = prompts.plan_text(generated.title, generated.approach, draft.steps)
        try:
            sizes = self._ask(
                "estimate",
                f"{situation}\n{plan_text}\n{prompts.risks_text(risks)}",
                prompts.SIZE_RISKS.format(currency=understanding.currency or "the user's currency"),
                RiskSizes,
                check=check,
                wording=too_dear,
                without=tidy,
            ).sizes
            # Choices from lists only, nothing that the user wrote.
            log.debug(
                "size_risks: %s",
                [
                    (s.risk, s.effect, s.delay, s.cost, s.only_too_little_money, s.same_cause_as)
                    for s in sizes
                ],
            )
            return sizes
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return []  # the risks are shown, but do not count in the simulation

    def _match_rates(
        self,
        understanding: Understanding,
        facts: list[Fact],
        allowed: set[float],
        drafts: list[Draft],
    ) -> tuple[list[BaseRate], dict[int, dict[int, BaseRate]]]:
        """Published figures for the goal, and for the risks of each plan. The model says what a figure
        is about, and the numbers come from the source. Without any figure it is not asked."""
        found = candidates(understanding, facts, self.language)
        if not found:
            return [], {}
        places = {
            f"R{number}": (n, risk)
            for number, (n, risk) in enumerate(
                ((n, risk) for n, d in enumerate(drafts) for risk in range(len(d.critique.risks))),
                1,
            )
        }
        risks = [
            (name, f"{drafts[n].critique.risks[r].description} (plan: {drafts[n].name})")
            for name, (n, r) in places.items()
        ]
        known = {c.ref: c for c in found}
        usable = allowed | {
            n
            for c in found
            for text in (c.what, c.quote, c.population, c.period, c.published)
            for n in numbers_in(text or "")
        }
        shares = numbers_in(prompts.candidates_text(found, []))
        usable |= shares

        def wrong(match) -> list[str]:
            texts = [match.difference]
            if match.rate in known and not known[match.rate].population:
                # For a listed figure these are known, and what the model writes is not used.
                texts += [match.population, match.period]
            problems = invented(texts, usable) or made_up_percentages(texts, shares)
            if match.rate not in known:
                problems.append(f"{match.rate} is not one of the figures")
            if match.about != "goal" and match.about not in places:
                problems.append(f'about must be "goal" or the name of a risk, not {match.about}')
            return problems

        def left_out(answer: RateMatches) -> list[str]:
            """From a real run: the pass rates for a driving test were passed over in silence."""
            missing = known.keys() - {m.rate for m in answer.matches}
            return [
                f'{name} is missing. If it does not fit, fit is "poor"' for name in sorted(missing)
            ]

        def drop_wrong(answer: RateMatches) -> None:
            answer.matches = [m for m in answer.matches if not wrong(m)]

        try:
            answer = self._ask(
                "estimate",
                prompts.situation(understanding, facts, self.today)
                + "\n"
                + prompts.candidates_text(found, risks),
                prompts.MATCH_RATES,
                RateMatches,
                check=lambda a: [p for m in a.matches for p in wrong(m)],
                wording=left_out,
                without=drop_wrong,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return [], {}
        # Names only, so that a test run shows why a figure was not used.
        log.debug(
            "match_rates: offered %s, chosen %s",
            [*known],
            [(m.rate, m.about, m.fit) for m in answer.matches],
        )
        for_goal: dict[str, BaseRate] = {}
        for_risks: dict[int, dict[int, BaseRate]] = {}
        # The closest first, because a risk can only have one.
        for match in sorted(answer.matches, key=lambda m: m.fit != "close"):
            if match.fit == "poor":
                continue
            rate = known[match.rate]
            if match.about == "goal":
                for_goal.setdefault(match.rate, base_rate(match, rate, True))
            if rate.counts:
                # Which risk a listed figure is about is known. The model once tied the share who pass a
                # driving test to the risk that the lessons cost too much.
                for n, draft in enumerate(drafts):
                    fitting = for_plan(rate, found, *draft.words())
                    figure = between([base_rate(match, c, False) for c in fitting])
                    for number, risk in enumerate(draft.critique.risks, 1):
                        if rate.is_about(risk.description):
                            for_risks.setdefault(n, {}).setdefault(number, figure)
            elif match.about != "goal":
                n, risk = places[match.about]
                for_risks.setdefault(n, {}).setdefault(risk + 1, base_rate(match, rate, False))
        return [*for_goal.values()], for_risks

    def _variants(
        self,
        drafts: list[Draft],
        rates: dict[int, dict[int, BaseRate]],
        understanding: Understanding,
        budget: float | None,
    ) -> list[Variant]:
        left = time_left(understanding.deadline, self.today)
        risks = [
            self._risks(draft, rates.get(n, {}), understanding) for n, draft in enumerate(drafts)
        ]
        plain = [simulate(d.steps, r, left, budget) for d, r in zip(drafts, risks, strict=True)]
        # The same for all, or the way that has more history would look dearer beside the others.
        corrections = self.past.corrections(
            [p.total_days for p in plain], [p.total_cost for p in plain], understanding.currency
        )
        factors = {c.what: c.factor for c in corrections if c.state == "used"}
        found = []
        for draft, its_risks, before in zip(drafts, risks, plain, strict=True):
            steps, outcome = draft.steps, before
            if factors:
                # What follows from the ranges is played again, so the chance fits them too.
                steps = scaled(steps, factors.get("days", 1), factors.get("cost", 1))
                outcome = simulate(steps, its_risks, left, budget)
            about = [
                c for c in corrections if c.what == "days" or before.total_cost.source == "estimate"
            ]
            shown = {c.what for c in about} & {*factors}
            found.append(
                Variant(
                    # The names of the ways are made to tell them apart, so they are kept.
                    title=draft.name,
                    approach=draft.generated.approach,
                    best_if=self._best_if(draft.outline.best_if) if draft.outline else None,
                    steps=steps,
                    total_days=outcome.total_days,
                    total_cost=outcome.total_cost,
                    chance=outcome.chance,
                    drivers=outcome.drivers,
                    risks=its_risks,
                    side_effects=draft.critique.side_effects,
                    assumptions=draft.critique.hidden_assumptions,
                    corrections=about,
                    plain_days=before.total_days if "days" in shown else None,
                    plain_cost=before.total_cost if "cost" in shown else None,
                )
            )
        return found

    def _risks(
        self, draft: Draft, rates: dict[int, BaseRate], understanding: Understanding
    ) -> list[PlanRisk]:
        risks = draft.critique.risks
        found = effects(draft.sizes, risks, rates, understanding.deadline, self.today)
        return [
            PlanRisk(**risk.model_dump(), effect=effect, lesson=draft.lessons.get(n))
            for n, (risk, effect) in enumerate(zip(risks, found, strict=True), 1)
        ]

    def _amounts(
        self, understanding: Understanding, facts: list[Fact], situation: str
    ) -> tuple[list[CalculatedAmount], list[Comparison]]:
        """Sums that separate the options, such as a profit, and which targets and limits they meet.
        The model only says what belongs together."""
        values = numeric_values(facts, None)
        self._progress("weigh_options")
        if len(values) < 2:
            return [], []
        amounts: list[CalculatedAmount] = []
        comparisons: list[Comparison] = []
        aims = [f for f in facts if f.ref in values and is_aim(f)]

        def check(answer: ProposedAmounts) -> list[str]:
            amounts.clear()
            comparisons.clear()
            problems = []
            for proposed in answer.amounts:
                try:
                    amounts.append(calculated(proposed, values, facts))
                except BadFormula as error:
                    problems.append(f'"{proposed.name}": {error}, or leave it out')
            for proposed in answer.comparisons:
                option = belongs_to(proposed.name, understanding.options) or as_listed(
                    proposed.option, understanding.options
                )
                try:
                    if option not in understanding.options:
                        raise BadFormula("option must be a listed option word for word")
                    comparisons.append(compared(proposed, option, values, facts))
                except BadFormula as error:
                    problems.append(f'"{proposed.name}": {error}')
            seen = {c.aim for c in comparisons} | {c.aim for c in answer.comparisons}
            problems += [
                f"{f.ref} is a target or a limit. Add a comparison for it"
                for f in aims
                if f.ref not in seen
                and not GAIN.search(f.label)
                and (loss_is_known(facts) or not is_loss_limit(f))
            ]
            return problems

        user = f"{situation}\n<numbers>\n{', '.join(values)}\n</numbers>"
        try:
            self._ask("weigh_options", user, prompts.PROPOSE_AMOUNTS, ProposedAmounts, check=check)
        except ModelError as error:
            if error.code != "bad_answer":
                raise
        return amounts, comparisons

    def _weigh(
        self,
        understanding: Understanding,
        facts: list[Fact],
        situation: str,
        allowed: set[float],
        amounts: list[CalculatedAmount],
        comparisons: list[Comparison],
    ) -> Weighing:
        self._progress("weigh_options")
        left = time_left(understanding.deadline, self.today)

        def wrong(text: str, option: str | None = None) -> list[str]:
            meaning = misnamed(text, amounts, comparisons, facts, option, understanding.options)
            return invented(text, allowed) + meaning + wrong_times(text, left)

        def check(answer: Weighing) -> list[str]:
            answer.choice = as_listed(answer.choice, understanding.options)
            for option in answer.options:
                option.option = as_listed(option.option, understanding.options)
            problems = invented(answer, allowed)
            found = [p for r in answer.reasons for p in wrong(r, answer.choice)]
            found += [
                p for o in answer.options for t in (*o.good, *o.bad) for p in wrong(t, o.option)
            ]
            problems += [p for p in dict.fromkeys(found) if p not in problems]
            if sorted(o.option for o in answer.options) != sorted(understanding.options):
                names = "; ".join(understanding.options)
                problems.append(f"options must be these, word for word, once each: {names}")
            if answer.choice not in understanding.options:
                if answer.choice.casefold() != "cannot tell":
                    problems.append(
                        'choice must be a listed option word for word, or "cannot tell"'
                    )
                elif not answer.missing:
                    problems.append("missing must list the facts that would settle it")
            return problems

        def drop_invented(answer: Weighing) -> None:
            answer.reasons = [r for r in answer.reasons if not wrong(r, answer.choice)]
            for option in answer.options:
                option.good = [t for t in option.good if not wrong(t, option.option)]
                option.bad = [t for t in option.bad if not wrong(t, option.option)]

        return self._ask(
            "weigh_options",
            situation,
            prompts.WEIGH_OPTIONS
            + (
                prompts.WEIGH_REPAIR
                if any(prompts.REPAIR.search(o) for o in understanding.options)
                else ""
            ),
            Weighing,
            understanding.stakes,
            facts,
            check=check,
            without=drop_invented,
            max_tokens=2000,
        )

    def _judge(
        self,
        understanding: Understanding,
        facts: list[Fact],
        checks: list[Check],
        chosen: Variant,
        rates: list[BaseRate],
        situation: str,
        allowed: set[float],
        least: tuple[float, float],
    ) -> tuple[Verdict, str | None]:
        """`least` is the days and the cost with every step at its lowest, without the user's history."""
        self._progress("judge_feasibility")
        rule = ""
        if rates:
            situation += "\n" + prompts.rates_text(rates)
            allowed = allowed | _shown_in(rates)
            rule = prompts.JUDGE_WITH_RATES

        last_try, left = False, time_left(understanding.deadline, self.today)
        enough = reached(checks, self.forecasts, self.language)
        asked_why = False

        def against_the_sums(answer: Assessment) -> list[str]:
            if enough and any(denied(r, enough) for r in answer.reasons):
                return [f"{enough.text}. So never say that it is too little or not reached"]
            return []

        def worse_than_the_sums(answer: Assessment) -> list[str]:
            """Only asked once, because something else can stop the goal."""
            nonlocal asked_why
            if asked_why or not enough or answer.outlook != "almost_none":
                return []
            asked_why = True
            return [f'{enough.text}. Choose "almost_none" only if something else stops the goal']

        urgent: str | None = None  # kept even if the rest of the answer cannot be used

        def assessment_problems(answer: Assessment) -> list[str]:
            nonlocal urgent
            if answer.urgent_safety and not unsupported(answer.urgent_safety, allowed):
                urgent = answer.urgent_safety
            problems = invented(answer, allowed) + wrong_in(answer, left)
            problems += against_the_sums(answer)
            if not answer.reasons:
                problems.append("reasons is empty")
            if answer.outlook == "cannot_tell" and not answer.missing and not last_try:
                problems.append("missing must list the facts that are needed")
            if answer.outlook == "if_changed" and answer.change.kind == "nothing":
                problems.append("change must say which limit has to change")
            return problems

        def drop_reasons(answer: Assessment) -> None:
            nonlocal last_try
            last_try = True
            if against_the_sums(answer):
                answer.reasons = [r for r in answer.reasons if not denied(r, enough)]
                if not answer.reasons and answer.outlook in ("if_changed", "almost_none"):
                    # It rested on a wrong sum only, and code has the right one.
                    answer.outlook, answer.reasons = "most", [enough.reason]
            answer.reasons = [
                r for r in answer.reasons if not invented(r, allowed) and not wrong_times(r, left)
            ]
            if wrong_times(answer.change.text, left):
                answer.change.text = ""
            answer.missing = [m for m in answer.missing if not wrong_times(m, left)]
            if answer.outlook == "if_changed" and answer.change.kind == "nothing":
                # It says two different things, so the limits that code compares decide.
                answer.outlook = "most"

        # The plan is not shown here. A convincing plan must not make the goal look easier.
        judged = True
        try:
            assessment = self._ask(
                "judge_feasibility",
                situation,
                prompts.ASSESS_GOAL + rule,
                Assessment,
                understanding.stakes,
                facts,
                check=assessment_problems,
                wording=lambda a: (
                    claims(a, _IMPOSSIBLE)
                    + worse_than_the_sums(a)
                    + [
                        _NO_RATE
                        for t in _texts(a)
                        if compares_without_rate(t, understanding, facts)
                    ][:1]
                ),
                without=drop_reasons,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            # The plans are done and worth showing. What code can compare still counts.
            judged = False
            assessment = Assessment.model_construct(
                reasons=[], outlook="cannot_tell", change=Change(kind="other", text=""),
                missing=[], urgent_safety=urgent,
            )  # fmt: skip
        # A reason must not contradict the verdict, as long as another one is left.
        fitting = [r for r in assessment.reasons if not _IMPOSSIBLE.search(r)]
        assessment.reasons = [
            r
            for r in fitting or assessment.reasons
            if not compares_without_rate(r, understanding, facts)
        ]
        missing = [
            RATE_LABEL[self.language].format(base=base, quote=quote)
            for base, quote in rates_missing(understanding, facts, only_users=True)
        ]
        verdict = decide(
            understanding, facts, checks, chosen.total_days, chosen.total_cost, assessment,
            self.today, missing, chosen.chance, rates, least,
            None if understanding.options else self.past.rate(),
        )  # fmt: skip
        if not judged and verdict.code == "undetermined":
            verdict.reasons = [Reason(code="not_judged")]
        return verdict, assessment.urgent_safety

    def _plan_problems(
        self, answer: GeneratedPlan, facts: list[Fact], allowed: set[float], currency: str
    ) -> list[str]:
        problems = named(answer)
        costs = _payable(facts, currency)
        shops = {f.ref: shop_price(f.label, f.evidence) for f in facts}
        for n, step in enumerate(answer.steps, 1):
            if any(not 1 <= earlier < n for earlier in step.after):
                problems.append(f"Step {n}: after may only contain numbers of earlier steps")
            if (step.pays_for or "").strip().lower() in (
                "",
                "null",
                "none",
                "nothing",
                "ingenting",
            ):
                step.pays_for = None
            several = cost_facts(step)
            offers = [shops.get(ref) for ref in several]
            if len(several) > 1 and costs.issuperset(several):
                if None in offers or len({*offers}) < len(offers):
                    problems.append(
                        f"Step {n}: cost_fact may only have several names if they are prices for the same "
                        "thing on different websites"
                    )
            elif step.cost_fact is not None and step.cost_fact not in costs:
                names = ", ".join(sorted(costs, key=lambda ref: int(ref[1:])))
                problems.append(
                    f"Step {n}: cost_fact must be {f'one of {names}' if names else 'null'}"
                    f"{', or null' if names else ''}"
                )
        # A plan may suggest amounts, such as three sessions a week. Likelihoods and prices it may
        # not, because they would look like facts.
        return problems + made_up_percentages(answer, allowed)

    def _explain(
        self,
        plan: Plan,
        critique: Critique,
        allowed: set[float],
        meaning: Callable[[Answer], list[str]],
        coming: set[float],
    ) -> str | None:
        """The summary is a help, not a result. Without a correct one, the plan is shown without."""
        self._progress("explain")

        def drop_effects(answer: Explanation) -> None:
            kept = [s for s in _SENTENCE.split(answer.summary) if not taken_as_effect(s, coming)]
            answer.summary = " ".join(kept) or answer.summary

        shown: set[float] = set(allowed) | set(range(1, len(plan.steps) + 1))
        for reason in [*plan.verdict.reasons, plan.verdict.change or Reason(code="none")]:
            shown |= {float(v) for v in reason.values.values() if isinstance(v, int | float)}
            shown |= numbers_in(reason.text or "")
        shown |= _shown_in(plan.rates)
        user = (
            self._situation(plan.understanding, plan.facts)
            + "\n"
            + prompts.result_text(plan.verdict, plan, critique)
            + (
                "\n" + prompts.comparisons_text(plan.comparisons, plan.facts)
                if plan.comparisons
                else ""
            )
            + ("\n" + prompts.rates_text(plan.rates) if plan.rates else "")
        )
        try:
            answer = self._ask(
                "explain",
                user,
                prompts.EXPLAIN,
                Explanation,
                plan.understanding.stakes,
                plan.facts,
                check=lambda a: (
                    invented(a, shown, fields="the summary") + claims(a, _VERDICT) + meaning(a)
                ),
                without=drop_effects,
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return None
        return answer.summary
