"""The steps from a goal to a plan. Each function is one step or a small group of them."""

import re
import threading
from collections.abc import Callable, Iterable
from datetime import date, datetime

from ..config.estimates import QUESTIONS_MAX, QUESTIONS_PER_ROUND
from ..config.live import PAGES_PER_SEARCH, RESULTS_SHOWN, SEARCHES_MAX
from ..inference.runtime import Runtime
from ..live.connectors.page import Page
from ..live.search import Result
from ..models import ModelError
from . import prompts
from .ask import ask
from .calculate import (
    BadFormula,
    deadline_date,
    numeric_values,
    run_check,
    steps_with_ranges,
    total_cost,
    total_days,
)
from .compare import GAIN, belongs_to, calculated, compared, is_aim, misnamed
from .currencies import RATE_LABEL, compares_without_rate, rates_missing
from .evidence import Search
from .numbers import numbers_in, percentages, unsupported
from .privacy import private_details
from .schemas import (
    READER,
    Answer,
    Assessment,
    CalculatedAmount,
    Check,
    CheckReview,
    Comparison,
    Critique,
    Explanation,
    Fact,
    GeneratedPlan,
    GoalNumber,
    HarmReview,
    ParsedGoal,
    PickedPages,
    Plan,
    ProposedAmounts,
    ProposedChecks,
    QueryReview,
    Question,
    Questions,
    Reason,
    Role,
    Searches,
    SplitOptions,
    Understanding,
    Verdict,
    Weighing,
)
from .schemas import Search as WebSearch
from .units import amount, is_calendar, with_period
from .verdict import blocker, budget_of, decide, recommend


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


# The start of every month in English and Swedish, and no unit at all.
_MONTHS = ("", "jan", "feb", "mar", "apr", "may", "maj", "jun", "jul", "aug", "sep", "oct", "okt",
           "nov", "dec")  # fmt: skip
_CURRENCY = re.compile(
    r"[$€£¥₹]|(?i:\b\d*(?:kr|kronor|sek|nok|dkk|eur|euros?|usd|dollars?|bucks|gbp|pounds?|pund|chf|francs?|"
    r"yen|jpy|zloty|pln|rupees?|inr|cad|aud)\b)"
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


class Pipeline:
    def __init__(
        self,
        runtime: Runtime,
        language: str,
        today: date,
        cancelled: threading.Event,
        progress: Callable[[str], None],
        *,
        online: bool = False,
    ):
        """`online` says that things can be looked up on the web after the questions."""
        self.runtime = runtime
        self.language = language
        self.today = today
        self._cancelled = cancelled
        self._progress = progress
        self._online = online
        # What could not be looked up, so that the plan does not take it for known.
        self.not_found: list[str] = []

    def _situation(self, understanding: Understanding, facts: list[Fact]) -> str:
        missing = rates_missing(understanding, facts)
        return prompts.situation(understanding, facts, self.today, self.not_found, missing)

    def _ask(self, step: str, user: str, instructions: str, shape, stakes=(), facts=(), **options):
        """`facts` are written out where the model used their names, such as F2."""
        return ask(
            self.runtime,
            step,
            prompts.system(self.language, list(stakes), user),
            f"{user}\n\n{instructions}",
            shape,
            cancelled=self._cancelled,
            names={
                f.ref: f"{prompts.number_text(f.value)} {f.unit or ''}".strip()
                if f.status == "known" and isinstance(f.value, int | float)
                else f"“{f.label}”"
                for f in facts
            },
            **options,
        )

    # Understand

    def understand(self, text: str) -> tuple[ParsedGoal, Understanding, list[Fact]]:
        self._progress("parse_goal")
        in_goal = numbers_in(text)

        def check(parsed: ParsedGoal) -> list[str]:
            problems = []
            try:
                deadline_date(parsed.deadline, self.today)
            except (ValueError, OverflowError):
                problems.append("deadline.date must be a real date as YYYY-MM-DD")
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
                elif number.value not in numbers_in(number.quote):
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
        )
        if parsed.harm != "none":
            # One word in a long answer is easily wrong, and declining is a serious step.
            review = self._ask(
                "parse_goal", prompts.goal(text, self.today), prompts.REVIEW_HARM, HarmReview
            )
            parsed.harm = review.harm
        elif parsed.options:
            parsed.options = self._split(text, list(dict.fromkeys(parsed.options)), parsed.matters)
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
        ]

    # Interview

    def search(self, understanding: Understanding) -> Search:
        """Looks for facts in the user's files."""
        self._progress("read_files")
        return Search(self._ask, understanding, self.today, self.language)

    def questions(
        self, understanding: Understanding, facts: list[Fact], files: Iterable[str] = ()
    ) -> list[Fact]:
        """`files` are the names of files that have been read already."""
        self._progress("find_gaps")
        asked = [f for f in facts if f.source == "answer"]
        limit = min(QUESTIONS_PER_ROUND, QUESTIONS_MAX - len(asked))
        if limit <= 0:
            return []

        answered = {f.ref for f in facts if f.status in ("known", "unknown")}

        def asked_before(question: Question) -> bool:
            return any(same_question(question.question, f.label) for f in facts)

        def repeated(question: Question) -> bool:
            return question.known_from in answered or asked_before(question)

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

        def problem(q: Question) -> str | None:
            if q.input == "number" and ":" in (q.unit or ""):
                q.input = "text"  # a time such as 3:45 is not one number
            if q.input == "number" and q.unit:
                # The model often writes the word instead of which currency it is.
                q.unit = _MONEY.sub(currency, q.unit).strip()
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
            ),
            Questions,
            understanding.stakes,
            facts,
            check=check,
            wording=ends_too_early,
            without=drop_wrong,
        )
        rank = {"high": 0, "medium": 1, "low": 2}
        # A question with little influence on the plan is not worth the user's time.
        useful = sorted(
            (q for q in answer.questions if q.impact != "low" and not repeated(q)),
            key=lambda q: rank[q.impact],
        )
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
        left = (understanding.deadline - self.today).days if understanding.deadline else None
        values = numeric_values(facts, left)
        if len(values) < 2:
            return []
        self._progress("check_numbers")
        situation = self._situation(understanding, facts)
        names = ", ".join(values)
        # What a website says is not enough to call a goal impossible. A central bank's rate is.
        from_pages = {
            f.ref for f in facts if f.source == "web" and f.evidence and f.evidence.place != "rate"
        }
        results: list[Check] = []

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
            return []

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
                used = set(re.findall(r"F\d+", result.needed_formula + result.available_formula))
                hard = around in ("", "null", "none") and not used & from_pages
                result = result.model_copy(update={"hard": hard})
            confirmed.append(result)
        return confirmed

    def early_verdict(self, understanding: Understanding, checks: list[Check]) -> Verdict | None:
        return blocker(understanding, checks, self.today)

    def plan(self, understanding: Understanding, facts: list[Fact], checks: list[Check]) -> Plan:
        stakes = understanding.stakes
        situation = self._situation(understanding, facts) + "\n" + prompts.checks_text(checks)
        allowed = supported_numbers(understanding, facts, self.today)
        for c in checks:
            for value in (c.needed, c.available):
                allowed |= {value, round(value), float(prompts.number_text(value))}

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
            if not weighing:
                return []
            about = (amounts, comparisons, facts)
            return list(dict.fromkeys(p for t in _texts(answer) for p in misnamed(t, *about)))

        def drop_references(answer: GeneratedPlan) -> None:
            """The size that the model chose is used when it points at something without a cost."""
            for n, step in enumerate(answer.steps, 1):
                step.after = [earlier for earlier in step.after if 1 <= earlier < n]
                if self._plan_problems(
                    answer.model_copy(update={"steps": [step.model_copy(update={"after": []})]}),
                    facts, allowed, (understanding.currency or "").lower(),
                ):  # fmt: skip
                    step.cost_fact = None

        self._progress("generate_plan")
        generated = self._ask(
            "generate_plan",
            situation,
            prompts.GENERATE_PLAN.format(
                currency=understanding.currency or "the user's currency",
                language=prompts.LANGUAGES[self.language],
            )
            + carry_out,
            GeneratedPlan,
            stakes,
            facts,
            check=lambda answer: self._plan_problems(
                answer, facts, allowed, (understanding.currency or "").lower()
            ),
            wording=meaning,
            without=drop_references,
            max_tokens=3500,
        )
        steps = steps_with_ranges(generated.steps, facts)
        days, cost = total_days(steps), total_cost(steps)

        self._progress("critique_plan")
        plan_text = prompts.plan_text(generated.title, generated.approach, steps)
        in_plan = allowed | {
            n for text in _texts(generated) for n in numbers_in(text)
        }  # numbers of the plan's own suggestions may be discussed

        def risk_problems(answer: Critique) -> list[str]:
            problems = [] if answer.risks else ["risks is empty"]
            problems += [
                f"There is no step {r.step}"
                for r in answer.risks
                if r.step is not None and not 1 <= r.step <= len(steps)
            ]
            return problems + invented(answer, in_plan | set(range(1, len(steps) + 1)))

        def drop_risks(answer: Critique) -> None:
            usable = in_plan | set(range(1, len(steps) + 1))
            for part in ("risks", "side_effects", "hidden_assumptions"):
                kept = [
                    x
                    for x in getattr(answer, part)
                    if not invented(x, usable)
                    and not any(
                        misnamed(t, amounts, comparisons, facts)
                        for t in (_texts(x) if weighing else ())
                    )
                ]
                setattr(answer, part, kept)

        critique = self._ask(
            "critique_plan",
            f"{situation}\n{plan_text}",
            prompts.CRITIQUE_PLAN,
            Critique,
            stakes,
            facts,
            check=risk_problems,
            wording=lambda a: claims(a, _IMPOSSIBLE) + meaning(a),
            without=drop_risks,
            max_tokens=3500,
        )

        if weighing:
            verdict, urgent = recommend(weighing, understanding.options), weighing.urgent_safety
        else:
            verdict, urgent = self._judge(
                understanding, facts, checks, days, cost, situation, allowed
            )

        plan = Plan(
            verdict=verdict,
            summary=None,
            urgent_safety=(urgent or "").strip() or None,
            title=generated.title,
            approach=generated.approach,
            steps=steps,
            total_days=days,
            total_cost=cost,
            days_left=(understanding.deadline - self.today).days
            if understanding.deadline
            else None,
            budget=budget_of(facts),
            checks=checks,
            options=options,
            amounts=amounts,
            comparisons=comparisons,
            risks=critique.risks,
            side_effects=critique.side_effects,
            assumptions=critique.hidden_assumptions,
            understanding=understanding,
            facts=facts,
        )
        plan.summary = self._explain(plan, critique, allowed, meaning)
        return plan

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
                if f.ref not in seen and not GAIN.search(f.label)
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

        def wrong(text: str, option: str | None = None) -> list[str]:
            meaning = misnamed(text, amounts, comparisons, facts, option, understanding.options)
            return invented(text, allowed) + meaning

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
            prompts.WEIGH_OPTIONS,
            Weighing,
            understanding.stakes,
            facts,
            check=check,
            without=drop_invented,
            max_tokens=2000,
        )

    def _judge(
        self, understanding, facts, checks, days, cost, situation, allowed
    ) -> tuple[Verdict, str | None]:
        self._progress("judge_feasibility")

        def assessment_problems(answer: Assessment) -> list[str]:
            problems = invented(answer, allowed)
            if not answer.reasons:
                problems.append("reasons is empty")
            if answer.outlook == "cannot_tell" and not answer.missing:
                problems.append("missing must list the facts that are needed")
            if answer.outlook == "if_changed" and answer.change.kind == "nothing":
                problems.append("change must say which limit has to change")
            return problems

        def drop_reasons(answer: Assessment) -> None:
            answer.reasons = [r for r in answer.reasons if not invented(r, allowed)]

        # The plan is not shown here. A convincing plan must not make the goal look easier.
        assessment = self._ask(
            "judge_feasibility",
            situation,
            prompts.ASSESS_GOAL,
            Assessment,
            understanding.stakes,
            facts,
            check=assessment_problems,
            wording=lambda a: (
                claims(a, _IMPOSSIBLE)
                + [_NO_RATE for t in _texts(a) if compares_without_rate(t, understanding, facts)][
                    :1
                ]
            ),
            without=drop_reasons,
        )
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
        verdict = decide(understanding, facts, checks, days, cost, assessment, self.today, missing)
        return verdict, assessment.urgent_safety

    def _plan_problems(
        self, answer: GeneratedPlan, facts: list[Fact], allowed: set[float], currency: str
    ) -> list[str]:
        problems = named(answer)
        costs = {
            f.ref
            for f in facts
            if f.status == "known"
            and f.role != "spending_limit"
            and isinstance(f.value, int | float)
            and f.value >= 0
            and amount(1, f.unit).dimensions == {currency: 1}
        }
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
            if step.cost_fact is not None and step.cost_fact not in costs:
                problems.append(f"Step {n}: cost_fact must be a fact with a cost, or null")
        # A plan may suggest amounts, such as three sessions a week. Likelihoods and prices it may
        # not, because they would look like facts.
        return problems + made_up_percentages(answer, allowed)

    def _explain(
        self,
        plan: Plan,
        critique: Critique,
        allowed: set[float],
        meaning: Callable[[Answer], list[str]],
    ) -> str | None:
        """The summary is a help, not a result. Without a correct one, the plan is shown without."""
        self._progress("explain")
        shown: set[float] = set(allowed) | set(range(1, len(plan.steps) + 1))
        for reason in [*plan.verdict.reasons, plan.verdict.change or Reason(code="none")]:
            shown |= {float(v) for v in reason.values.values() if isinstance(v, int | float)}
            shown |= numbers_in(reason.text or "")
        user = (
            self._situation(plan.understanding, plan.facts)
            + "\n"
            + prompts.result_text(plan.verdict, plan, critique)
            + (
                "\n" + prompts.comparisons_text(plan.comparisons, plan.facts)
                if plan.comparisons
                else ""
            )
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
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            return None
        return answer.summary
